import * as cdk from 'aws-cdk-lib';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as apigateway from 'aws-cdk-lib/aws-apigateway';
import * as s3 from 'aws-cdk-lib/aws-s3';
import * as events from 'aws-cdk-lib/aws-events';
import * as targets from 'aws-cdk-lib/aws-events-targets';
import * as sns from 'aws-cdk-lib/aws-sns';
import * as sqs from 'aws-cdk-lib/aws-sqs';
import * as subscriptions from 'aws-cdk-lib/aws-sns-subscriptions';
import * as lambdaEventSources from 'aws-cdk-lib/aws-lambda-event-sources';
import { Construct } from 'constructs';
import * as path from 'path';

export class SpacebookStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    // ────────────────────────────────────────────
    // DynamoDB Tables
    // ────────────────────────────────────────────

    const usersTable = new dynamodb.Table(this, 'UsersTable', {
      tableName: 'SpaceBook-Users',
      partitionKey: { name: 'userId', type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    usersTable.addGlobalSecondaryIndex({
      indexName: 'EmailIndex',
      partitionKey: { name: 'email', type: dynamodb.AttributeType.STRING },
    });

    const spacesTable = new dynamodb.Table(this, 'SpacesTable', {
      tableName: 'SpaceBook-Spaces',
      partitionKey: { name: 'spaceId', type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    spacesTable.addGlobalSecondaryIndex({
      indexName: 'TypeIndex',
      partitionKey: { name: 'type', type: dynamodb.AttributeType.STRING },
      sortKey: { name: 'name', type: dynamodb.AttributeType.STRING },
    });

    const bookingTable = new dynamodb.Table(this, 'bookingTable', {
      tableName: 'SpaceBook-Bookings',
      partitionKey: { name: 'bookingId', type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    bookingTable.addGlobalSecondaryIndex({
      indexName: 'SpaceIndex',
      partitionKey: { name: 'spaceId', type: dynamodb.AttributeType.STRING },
      sortKey: { name: 'startTime', type: dynamodb.AttributeType.STRING },
    });

    bookingTable.addGlobalSecondaryIndex({
      indexName: 'UserIndex',
      partitionKey: { name: 'userId', type: dynamodb.AttributeType.STRING },
      sortKey: { name: 'startTime', type: dynamodb.AttributeType.STRING },
    });

    const reviewTable = new dynamodb.Table(this, 'ReviewTable', {
      tableName: 'SpaceBook-Reviews',
      partitionKey: { name: 'reviewId', type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    reviewTable.addGlobalSecondaryIndex({
      indexName: 'SpaceIndex',
      partitionKey: { name: 'spaceId', type: dynamodb.AttributeType.STRING },
      sortKey: { name: 'createdAt', type: dynamodb.AttributeType.STRING },
    });

    reviewTable.addGlobalSecondaryIndex({                                                                                                                                                                     
      indexName: 'BookingIndex',                
      partitionKey: { name: 'bookingId', type: dynamodb.AttributeType.STRING },                                                                                                                               
    });                                                                                                                                                                 
                                                                                                                                                                                                             
    reviewTable.addGlobalSecondaryIndex({
      indexName: 'UserIndex',                                                                                                                                                                                 
      partitionKey: { name: 'userId', type: dynamodb.AttributeType.STRING },
      sortKey: { name: 'createdAt', type: dynamodb.AttributeType.STRING },
    });    

    // ────────────────────────────────────────────
    // S3 Bucket for Space Photos
    // ────────────────────────────────────────────

    const photosBucket = new s3.Bucket(this, 'SpacePhotosBucket', {
      bucketName: `spacebook-photos-${this.account}`,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
      autoDeleteObjects: true,
      cors: [
        {
          allowedHeaders: ['*'],
          allowedMethods: [s3.HttpMethods.PUT, s3.HttpMethods.GET, s3.HttpMethods.POST, s3.HttpMethods.HEAD],
          allowedOrigins: ['*'],
          exposedHeaders: ['ETag'],
          maxAge: 3600,
        },
      ],
    });

    // ────────────────────────────────────────────
    // Lambda Helpers
    // ────────────────────────────────────────────

    const createPythonLambda = (
      name: string,
      servicePath: string,
      handler: string,
      envVars: Record<string, string>,
    ): lambda.Function => {
      return new lambda.Function(this, name, {
        runtime: lambda.Runtime.PYTHON_3_12,
        code: lambda.Code.fromAsset(path.join(__dirname, '..', 'services', servicePath)),
        handler: handler,
        timeout: cdk.Duration.seconds(15),
        memorySize: 256,
        environment: {
          TZ: 'America/Los_Angeles',
          ...envVars,
        },
      });
    };

    // ────────────────────────────────────────────
    // User Service Lambdas
    // ────────────────────────────────────────────

    const userEnv = { TABLE_NAME: usersTable.tableName };

    const registerFn = createPythonLambda('RegisterFn', 'user', 'register.handler', userEnv);
    const loginFn = createPythonLambda('LoginFn', 'user', 'login.handler', userEnv);
    const getProfileFn = createPythonLambda('GetProfileFn', 'user', 'get_profile.handler', userEnv);
    const updateUserFn = createPythonLambda('UpdateUserFn', 'user', 'update_user.handler', userEnv);

    usersTable.grantReadWriteData(registerFn);
    usersTable.grantReadData(loginFn);
    usersTable.grantReadData(getProfileFn);
    usersTable.grantReadWriteData(updateUserFn);

    // ────────────────────────────────────────────
    // Space Service Lambdas
    // ────────────────────────────────────────────

    const spaceEnv = {
      TABLE_NAME: spacesTable.tableName,
      BUCKET_NAME: photosBucket.bucketName,
    };

    const createSpaceFn = createPythonLambda('CreateSpaceFn', 'space', 'create_space.handler', spaceEnv);
    const getSpaceFn = createPythonLambda('GetSpaceFn', 'space', 'get_space.handler', spaceEnv);
    const listSpacesFn = createPythonLambda('ListSpacesFn', 'space', 'list_spaces.handler', spaceEnv);
    const updateSpaceFn = createPythonLambda('UpdateSpaceFn', 'space', 'update_space.handler', spaceEnv);
    const deleteSpaceFn = createPythonLambda('DeleteSpaceFn', 'space', 'delete_space.handler', spaceEnv);
    const getUploadUrlFn = createPythonLambda('GetUploadUrlFn', 'space', 'get_upload_url.handler', spaceEnv);

    spacesTable.grantReadWriteData(createSpaceFn);
    spacesTable.grantReadData(getSpaceFn);
    spacesTable.grantReadData(listSpacesFn);
    spacesTable.grantReadWriteData(updateSpaceFn);
    spacesTable.grantReadWriteData(deleteSpaceFn);
    photosBucket.grantPut(getUploadUrlFn);
    photosBucket.grantRead(getSpaceFn);
    photosBucket.grantRead(listSpacesFn);
    
    // ────────────────────────────────────────────
    // Bookings Service Lambdas
    // ────────────────────────────────────────────
    const bookingEnv = { TABLE_NAME: bookingTable.tableName };

    const createBookingFn = createPythonLambda('CreateBookingFn', 'booking', 'create_booking.handler', bookingEnv);
    const getBookingFn = createPythonLambda('GetBookingFn', 'booking', 'get_booking.handler', bookingEnv);
    const listBookingsFn = createPythonLambda('ListBookingsFn', 'booking', 'list_bookings.handler', bookingEnv);
    const cancelBookingFn = createPythonLambda('CancelBookingFn', 'booking', 'cancel_booking.handler', bookingEnv);
    const checkInFn = createPythonLambda('checkInFn', 'booking', 'check_in.handler', bookingEnv);
    const dismissNotificationFn = createPythonLambda('DismissNotificationFn', 'booking', 'dismiss_notification.handler', bookingEnv);

    bookingTable.grantReadWriteData(createBookingFn)
    bookingTable.grantReadData(getBookingFn)
    bookingTable.grantReadData(listBookingsFn)
    bookingTable.grantReadWriteData(cancelBookingFn)
    bookingTable.grantReadWriteData(checkInFn)
    bookingTable.grantReadWriteData(dismissNotificationFn)
    
    // ────────────────────────────────────────────
    // Reviews Service Lambdas
    // ────────────────────────────────────────────
    const reviewEnv = {
      TABLE_NAME: reviewTable.tableName,
      BOOKING_TABLE_NAME: bookingTable.tableName,
      SPACE_TABLE_NAME: spacesTable.tableName,
    };
    const createReviewFn = createPythonLambda('CreateReviewFn', 'review', 'create_review.handler', reviewEnv);
    const listReviewsFn = createPythonLambda('ListReviewsFn', 'review', 'list_reviews.handler', reviewEnv);

    reviewTable.grantReadWriteData(createReviewFn);
    reviewTable.grantReadData(listReviewsFn);
    bookingTable.grantReadData(createReviewFn);
    spacesTable.grantReadWriteData(createReviewFn);

    // ────────────────────────────────────────────
    // Reminder Service Lambdas
    // ────────────────────────────────────────────

    const processRemindersFn = createPythonLambda('ProcessRemindersFn', 'reminder', 'process_reminders.handler', {
      TABLE_NAME: bookingTable.tableName,
    });

    bookingTable.grantReadData(processRemindersFn);

    new events.Rule(this, 'ProcessRemindersSchedule', {
      schedule: events.Schedule.rate(cdk.Duration.minutes(1)),
      targets: [new targets.LambdaFunction(processRemindersFn)],
    });

    // ────────────────────────────────────────────
    // Auto Release Service Lambda
    // ────────────────────────────────────────────

    const autoReleaseFn = createPythonLambda('AutoReleaseFn', 'auto_release', 'auto_release.handler', {
      TABLE_NAME: bookingTable.tableName,
    });

    bookingTable.grantReadWriteData(autoReleaseFn);

    new events.Rule(this, 'AutoReleaseSchedule', {
      schedule: events.Schedule.rate(cdk.Duration.minutes(2)),
      targets: [new targets.LambdaFunction(autoReleaseFn)],
    });

    // ────────────────────────────────────────────
    // Analytics Service
    // ────────────────────────────────────────────

    const analyticsTable = new dynamodb.Table(this, 'AnalyticsTable', {
      tableName: 'SpaceBook-Analytics',
      partitionKey: { name: 'metricType', type: dynamodb.AttributeType.STRING },
      sortKey: { name: 'metricKey', type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    // SNS Topic for analytics events
    const analyticsEventsTopic = new sns.Topic(this, 'AnalyticsEventsTopic', {
      topicName: 'SpaceBook-AnalyticsEvents',
    });

    // SQS Queue + Dead Letter Queue
    const analyticsDLQ = new sqs.Queue(this, 'AnalyticsDLQ', {
      queueName: 'SpaceBook-AnalyticsDLQ',
      retentionPeriod: cdk.Duration.days(14),
    });

    const analyticsQueue = new sqs.Queue(this, 'AnalyticsQueue', {
      queueName: 'SpaceBook-AnalyticsQueue',
      visibilityTimeout: cdk.Duration.seconds(60),
      deadLetterQueue: {
        queue: analyticsDLQ,
        maxReceiveCount: 3,
      },
    });

    // Subscribe SQS to SNS
    analyticsEventsTopic.addSubscription(
      new subscriptions.SqsSubscription(analyticsQueue)
    );

    // Analytics Lambdas
    const processAnalyticsEventFn = createPythonLambda(
      'ProcessAnalyticsEventFn',
      'analytics',
      'process_event.handler',
      { ANALYTICS_TABLE_NAME: analyticsTable.tableName }
    );

    const getAnalyticsFn = createPythonLambda(
      'GetAnalyticsFn',
      'analytics',
      'get_analytics.handler',
      {
        ANALYTICS_TABLE_NAME: analyticsTable.tableName,
        USERS_TABLE_NAME: usersTable.tableName,
      }
    );

    analyticsTable.grantReadWriteData(processAnalyticsEventFn);
    analyticsTable.grantReadData(getAnalyticsFn);
    usersTable.grantReadData(getAnalyticsFn);

    // SQS triggers the analytics processor
    processAnalyticsEventFn.addEventSource(
      new lambdaEventSources.SqsEventSource(analyticsQueue, { batchSize: 10 })
    );

    // Grant existing Lambdas permission to publish to SNS
    analyticsEventsTopic.grantPublish(createBookingFn);
    analyticsEventsTopic.grantPublish(cancelBookingFn);
    analyticsEventsTopic.grantPublish(checkInFn);
    analyticsEventsTopic.grantPublish(autoReleaseFn);
    analyticsEventsTopic.grantPublish(createReviewFn);

    // Add SNS topic ARN to existing Lambdas
    createBookingFn.addEnvironment('SNS_TOPIC_ARN', analyticsEventsTopic.topicArn);
    cancelBookingFn.addEnvironment('SNS_TOPIC_ARN', analyticsEventsTopic.topicArn);
    checkInFn.addEnvironment('SNS_TOPIC_ARN', analyticsEventsTopic.topicArn);
    autoReleaseFn.addEnvironment('SNS_TOPIC_ARN', analyticsEventsTopic.topicArn);
    createReviewFn.addEnvironment('SNS_TOPIC_ARN', analyticsEventsTopic.topicArn);

    // ────────────────────────────────────────────
    // API Gateway
    // ────────────────────────────────────────────

    const api = new apigateway.RestApi(this, 'SpacebookApi', {
      restApiName: 'SpaceBook API',
      defaultCorsPreflightOptions: {
        allowOrigins: apigateway.Cors.ALL_ORIGINS,
        allowMethods: apigateway.Cors.ALL_METHODS,
        allowHeaders: ['Content-Type', 'Authorization'],
      },
    });

    // /users
    const usersResource = api.root.addResource('users');
    usersResource.addResource('register').addMethod('POST', new apigateway.LambdaIntegration(registerFn));
    usersResource.addResource('login').addMethod('POST', new apigateway.LambdaIntegration(loginFn));
    const singleUser = usersResource.addResource('{userId}');
    singleUser.addMethod('GET', new apigateway.LambdaIntegration(getProfileFn));
    singleUser.addMethod('PUT', new apigateway.LambdaIntegration(updateUserFn));

    // /spaces
    const spacesResource = api.root.addResource('spaces');
    spacesResource.addMethod('GET', new apigateway.LambdaIntegration(listSpacesFn));
    spacesResource.addMethod('POST', new apigateway.LambdaIntegration(createSpaceFn));

    const singleSpace = spacesResource.addResource('{spaceId}');
    singleSpace.addMethod('GET', new apigateway.LambdaIntegration(getSpaceFn));
    singleSpace.addMethod('PUT', new apigateway.LambdaIntegration(updateSpaceFn));
    singleSpace.addMethod('DELETE', new apigateway.LambdaIntegration(deleteSpaceFn));

    singleSpace.addResource('upload-url').addMethod('GET', new apigateway.LambdaIntegration(getUploadUrlFn));

    // /bookings
    const bookingsResource = api.root.addResource('bookings');
    bookingsResource.addMethod('GET', new apigateway.LambdaIntegration(listBookingsFn));
    bookingsResource.addMethod('POST', new apigateway.LambdaIntegration(createBookingFn));

    const singleBooking = bookingsResource.addResource('{bookingId}');
    singleBooking.addMethod('GET', new apigateway.LambdaIntegration(getBookingFn))
    singleBooking.addResource('cancel').addMethod('PUT', new apigateway.LambdaIntegration(cancelBookingFn) )
    singleBooking.addResource('checkin').addMethod('PUT', new apigateway.LambdaIntegration(checkInFn));
    singleBooking.addResource('dismiss').addMethod('PUT', new apigateway.LambdaIntegration(dismissNotificationFn));

    // /reviews
    const reviewsResource = api.root.addResource('reviews');
    reviewsResource.addMethod('GET', new apigateway.LambdaIntegration(listReviewsFn));
    reviewsResource.addMethod('POST', new apigateway.LambdaIntegration(createReviewFn));

    // /analytics
    const analyticsResource = api.root.addResource('analytics');
    analyticsResource.addMethod('GET', new apigateway.LambdaIntegration(getAnalyticsFn));

    // ────────────────────────────────────────────
    // Outputs
    // ────────────────────────────────────────────

    new cdk.CfnOutput(this, 'ApiUrl', {
      value: api.url,
      description: 'SpaceBook API Gateway URL',
    });

    new cdk.CfnOutput(this, 'PhotosBucketName', {
      value: photosBucket.bucketName,
      description: 'S3 bucket for space photos',
    });
  }
}
