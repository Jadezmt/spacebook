#!/usr/bin/env node
import * as cdk from 'aws-cdk-lib';
import { SpacebookStack } from '../lib/spacebook-stack';

const app = new cdk.App();
new SpacebookStack(app, 'SpacebookStack', {
  env: {
    account: process.env.CDK_DEFAULT_ACCOUNT,
    region: process.env.CDK_DEFAULT_REGION || 'us-east-1',
  },
});
