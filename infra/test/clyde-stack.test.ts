import * as assert from "node:assert/strict";
import * as cdk from "aws-cdk-lib";
import { Match, Template } from "aws-cdk-lib/assertions";
import { ClydeStack } from "../lib/clyde-stack";

const app = new cdk.App();
const stack = new ClydeStack(app, "Clyde", {
  env: { account: "123456789012", region: "us-east-1" },
  githubRepo: "mobtownlabs/clydeTheBard",
  githubBranch: "main",
  githubImmutableRepo: "mobtownlabs@213970/clydeTheBard@1088342263",
  createGithubOidcProvider: false,
});
const t = Template.fromStack(stack);
let failures = 0;
function check(name: string, fn: () => void) {
  try {
    fn();
    console.log(`PASS ${name}`);
  } catch (e) {
    failures++;
    console.log(`FAIL ${name}: ${(e as Error).message.split("\n")[0]}`);
  }
}

check("security group has no ingress", () => {
  const sgs = t.findResources("AWS::EC2::SecurityGroup");
  assert.ok(Object.keys(sgs).length >= 1);
  for (const sg of Object.values(sgs)) assert.equal(sg.Properties.SecurityGroupIngress, undefined);
  assert.equal(Object.keys(t.findResources("AWS::EC2::SecurityGroupIngress")).length, 0);
});

check("instance is t4g.micro, termination-protected, IMDSv2", () => {
  t.hasResourceProperties("AWS::EC2::Instance", {
    InstanceType: "t4g.micro",
    DisableApiTermination: true,
    MetadataOptions: Match.objectLike({ HttpTokens: "required" }),
  });
});

check("deploy role trusts only main of this repo (both subject forms)", () => {
  t.hasResourceProperties("AWS::IAM::Role", {
    RoleName: "clyde-github-deploy",
    AssumeRolePolicyDocument: Match.objectLike({
      Statement: Match.arrayWith([
        Match.objectLike({
          Condition: Match.objectLike({
            StringEquals: Match.objectLike({
              "token.actions.githubusercontent.com:sub": [
                "repo:mobtownlabs/clydeTheBard:ref:refs/heads/main",
                "repo:mobtownlabs@213970/clydeTheBard@1088342263:ref:refs/heads/main",
              ],
            }),
          }),
        }),
      ]),
    }),
  });
});

check("OIDC provider is imported, not created", () => {
  assert.equal(Object.keys(t.findResources("Custom::AWSCDKOpenIdConnectProvider")).length, 0);
  assert.equal(Object.keys(t.findResources("AWS::IAM::OIDCProvider")).length, 0);
});

check("bucket lifecycle: deploy/ 30 days, backups/ 120 days", () => {
  t.hasResourceProperties("AWS::S3::Bucket", {
    LifecycleConfiguration: {
      Rules: Match.arrayWith([
        Match.objectLike({ Prefix: "backups/", ExpirationInDays: 120 }),
        Match.objectLike({ Prefix: "deploy/", ExpirationInDays: 30 }),
      ]),
    },
  });
});

check("outputs InstanceId, Bucket, DeployRoleArn", () => {
  for (const o of ["InstanceId", "Bucket", "DeployRoleArn"]) t.hasOutput(o, {});
});

check("instance role cannot write parameters", () => {
  const json = JSON.stringify(t.toJSON());
  assert.ok(!json.includes("ssm:PutParameter"));
});

check("user data installs python3.11 with pip and sqlite", () => {
  const json = JSON.stringify(t.toJSON());
  assert.ok(json.includes("dnf install -y python3.11 python3.11-pip sqlite"));
});

if (failures) {
  console.log(`${failures} failed`);
  process.exit(1);
}
