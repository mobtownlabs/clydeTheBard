import * as cdk from "aws-cdk-lib";
import * as ec2 from "aws-cdk-lib/aws-ec2";
import * as iam from "aws-cdk-lib/aws-iam";
import * as s3 from "aws-cdk-lib/aws-s3";
import { Construct } from "constructs";

export interface ClydeStackProps extends cdk.StackProps {
  /** owner/name of the GitHub repo allowed to deploy, e.g. mobtownlabs/clydeTheBard */
  githubRepo: string;
  githubBranch: string;
  /** The repo as GitHub's immutable OIDC subject names it, owner@ownerId/name@repoId. */
  githubImmutableRepo?: string;
  /** Set false if the account already has the token.actions.githubusercontent.com provider. */
  createGithubOidcProvider: boolean;
}

/**
 * One small arm64 instance running the Clyde Discord bot as a systemd service.
 * No inbound ports: the bot connects out to Discord, and shell access is SSM Session Manager.
 * Secrets live in SSM Parameter Store under /clyde/config/. GitHub Actions deploys with OIDC
 * by uploading a tarball to S3 and running deploy/remote-deploy.sh through SSM Run Command.
 */
export class ClydeStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props: ClydeStackProps) {
    super(scope, id, props);

    const vpc = new ec2.Vpc(this, "Vpc", {
      maxAzs: 1,
      natGateways: 0,
      subnetConfiguration: [{ name: "public", subnetType: ec2.SubnetType.PUBLIC, cidrMask: 24 }],
    });

    const bucket = new s3.Bucket(this, "Data", {
      encryption: s3.BucketEncryption.S3_MANAGED,
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      enforceSSL: true,
      versioned: true,
      removalPolicy: cdk.RemovalPolicy.RETAIN,
      lifecycleRules: [
        { prefix: "backups/", expiration: cdk.Duration.days(120), noncurrentVersionExpiration: cdk.Duration.days(30) },
        { prefix: "deploy/", expiration: cdk.Duration.days(30) },
      ],
    });

    const sg = new ec2.SecurityGroup(this, "Host", { vpc, description: "clyde: outbound only", allowAllOutbound: true });

    const role = new iam.Role(this, "InstanceRole", {
      assumedBy: new iam.ServicePrincipal("ec2.amazonaws.com"),
      managedPolicies: [iam.ManagedPolicy.fromAwsManagedPolicyName("AmazonSSMManagedInstanceCore")],
    });
    role.addToPolicy(
      new iam.PolicyStatement({
        actions: ["ssm:GetParameter", "ssm:GetParameters", "ssm:GetParametersByPath"],
        resources: [this.formatArn({ service: "ssm", resource: "parameter", resourceName: "clyde/*" })],
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        actions: ["kms:Decrypt"],
        resources: ["*"],
        conditions: { StringEquals: { "kms:ViaService": `ssm.${this.region}.amazonaws.com` } },
      }),
    );
    bucket.grantReadWrite(role);

    const userData = ec2.UserData.forLinux();
    userData.addCommands(
      "set -euxo pipefail",
      "dnf install -y python3.11 python3.11-pip sqlite",
      "id clyde >/dev/null 2>&1 || useradd --system --create-home clyde",
      "mkdir -p /opt/clyde/releases /opt/clyde/data",
      "chown -R clyde:clyde /opt/clyde",
    );

    const instance = new ec2.Instance(this, "Server", {
      vpc,
      vpcSubnets: { subnetType: ec2.SubnetType.PUBLIC },
      instanceType: new ec2.InstanceType("t4g.micro"),
      // Pinned in cdk.context.json so a new AMI release never replaces the instance (and its DB).
      machineImage: ec2.MachineImage.latestAmazonLinux2023({ cpuType: ec2.AmazonLinuxCpuType.ARM_64, cachedInContext: true }),
      securityGroup: sg,
      role,
      userData,
      associatePublicIpAddress: true,
      blockDevices: [
        { deviceName: "/dev/xvda", volume: ec2.BlockDeviceVolume.ebs(8, { encrypted: true, volumeType: ec2.EbsDeviceVolumeType.GP3 }) },
      ],
    });
    const cfn = instance.node.defaultChild as ec2.CfnInstance;
    cfn.disableApiTermination = true;
    cfn.addPropertyOverride("MetadataOptions", { HttpTokens: "required", HttpEndpoint: "enabled", HttpPutResponseHopLimit: 1 });

    // ---------------------------------------------------------------- GitHub OIDC deploy role
    const providerArn = `arn:aws:iam::${this.account}:oidc-provider/token.actions.githubusercontent.com`;
    const provider = props.createGithubOidcProvider
      ? new iam.OpenIdConnectProvider(this, "GithubOidc", {
          url: "https://token.actions.githubusercontent.com",
          clientIds: ["sts.amazonaws.com"],
        })
      : iam.OpenIdConnectProvider.fromOpenIdConnectProviderArn(this, "GithubOidc", providerArn);

    const deployRole = new iam.Role(this, "GithubDeployRole", {
      roleName: "clyde-github-deploy",
      maxSessionDuration: cdk.Duration.hours(1),
      assumedBy: new iam.WebIdentityPrincipal(provider.openIdConnectProviderArn, {
        StringEquals: {
          "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
          "token.actions.githubusercontent.com:sub": [props.githubRepo, props.githubImmutableRepo]
            .filter((r): r is string => !!r)
            .map((r) => `repo:${r}:ref:refs/heads/${props.githubBranch}`),
        },
      }),
    });
    bucket.grantPut(deployRole, "deploy/*");
    deployRole.addToPolicy(
      new iam.PolicyStatement({
        actions: ["ssm:SendCommand"],
        resources: [
          `arn:aws:ec2:${this.region}:${this.account}:instance/${instance.instanceId}`,
          `arn:aws:ssm:${this.region}::document/AWS-RunShellScript`,
        ],
      }),
    );
    deployRole.addToPolicy(
      new iam.PolicyStatement({ actions: ["ssm:GetCommandInvocation", "ssm:ListCommandInvocations"], resources: ["*"] }),
    );

    new cdk.CfnOutput(this, "InstanceId", { value: instance.instanceId });
    new cdk.CfnOutput(this, "Bucket", { value: bucket.bucketName });
    new cdk.CfnOutput(this, "DeployRoleArn", { value: deployRole.roleArn });
  }
}
