#!/usr/bin/env node
import * as cdk from 'aws-cdk-lib';
import { SpacebookStack } from '../lib/spacebook-stack';

const app = new cdk.App();

// With -c sharedRoleArn=... (accounts that can not create IAM roles) the stack is deployed with the
// caller's own credentials and its code is uploaded to a bucket named with -c assetsBucket=...,
// instead of going through the roles `cdk bootstrap` would create.
const withoutBootstrap = app.node.tryGetContext('sharedRoleArn')
  ? new cdk.CliCredentialsStackSynthesizer({
      fileAssetsBucketName: app.node.tryGetContext('assetsBucket'),
    })
  : undefined;

new SpacebookStack(app, 'SpacebookStack', {
  env: {
    account: process.env.CDK_DEFAULT_ACCOUNT,
    region: process.env.CDK_DEFAULT_REGION || 'us-east-1',
  },
  synthesizer: withoutBootstrap,
});
