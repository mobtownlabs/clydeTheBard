#!/usr/bin/env node
import * as cdk from "aws-cdk-lib";
import { ClydeStack } from "../lib/clyde-stack";

const app = new cdk.App();
new ClydeStack(app, "Clyde", {
  env: {
    account: process.env.CDK_DEFAULT_ACCOUNT ?? "524320491540",
    region: process.env.CDK_DEFAULT_REGION ?? "us-east-1",
  },
  githubRepo: app.node.tryGetContext("githubRepo"),
  githubBranch: app.node.tryGetContext("githubBranch"),
  githubImmutableRepo: app.node.tryGetContext("githubImmutableRepo"),
  createGithubOidcProvider: app.node.tryGetContext("createGithubOidcProvider") !== false,
});
