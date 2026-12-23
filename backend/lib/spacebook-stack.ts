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
import * as iam from 'aws-cdk-lib/aws-iam';
import * as scheduler from 'aws-cdk-lib/aws-scheduler';
import * as secretsmanager from 'aws-cdk-lib/aws-secretsmanager';
import { Construct } from 'constructs';
import * as path from 'path';

export class SpacebookStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    // Some accounts (AWS Academy Learner Lab) do not allow creating IAM roles. Deploying with
    //   -c labRoleArn=arn:aws:iam::<account>:role/LabRole
    // makes every function, and the scheduler, use that existing role instead.
    const labRoleArn: string | undefined = this.node.tryGetContext('labRoleArn');

    // Bookings are made in the venue's wall-clock time (-c venueTimezone=Europe/Berlin);
    // everything else is stored in UTC. See services/common/clock.py.
    const venueTimezone: string = this.node.tryGetContext('venueTimezone') ?? 'America/Los_Angeles';
    const sharedRole = labRoleArn
      ? iam.Role.fromRoleArn(this, 'SharedRole', labRoleArn, { mutable: false })
      : undefined;

    // Where the web app is served:
    //   -c webOrigin=https://app.example.com      (several: comma-separated)
    // Only pages from these origins may read the API's answers, and the links in mails point at
    // the first one. Without the setting it is the frontend's dev server: a deployment that has
    // no web app yet is called by scripts, which do not look at CORS headers, and a developer
    // running the frontend locally against it still works. No other website may call it by default.
    const webOrigins = String(this.node.tryGetContext('webOrigin') ?? 'http://localhost:5173')
      .split(',').map((origin) => origin.trim().replace(/\/+$/, '')).filter((origin) => origin);
    for (const origin of webOrigins) {
      if (!/^https?:\/\/[^\/*\s]+$/.test(origin)) {
        throw new Error(`webOrigin: "${origin}" is not an origin (expected scheme://host[:port], no path, no wildcard)`);
      }
    }
    if (webOrigins.length === 0) {
      throw new Error('webOrigin: give at least one origin, or leave the setting out');
    }

    // The address mail is sent from, verified in Amazon SES beforehand:
    //   -c mailFrom=no-reply@example.com
    // Without it the stack sends no mail: reset and confirmation links are made but go nowhere.
    const mailFrom: string | undefined = this.node.tryGetContext('mailFrom');
    if (mailFrom !== undefined && !/^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$/.test(mailFrom)) {
      throw new Error(`mailFrom: "${mailFrom}" is not a plain email address`);
    }

    // Whether an account must confirm its email address before it may book:
    //   -c requireVerifiedEmail=true|false
    // On by default where mail can be sent, off where it can not, so a deployment without SES
    // keeps working.
    const requireVerifiedSetting = this.node.tryGetContext('requireVerifiedEmail');
    const requireVerifiedEmail = requireVerifiedSetting === undefined ? !!mailFrom : String(requireVerifiedSetting) === 'true';
    if (requireVerifiedEmail && !mailFrom) {
      throw new Error('requireVerifiedEmail needs mailFrom: without a sender nobody could confirm an address');
    }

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
      // Every status change is read off this stream to publish events and arm timers.
      stream: dynamodb.StreamViewType.NEW_AND_OLD_IMAGES,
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

    // One item per (space, 30-minute slot). Holding the item is what makes a booking exclusive.
    const slotsTable = new dynamodb.Table(this, 'SlotsTable', {
      tableName: 'SpaceBook-Slots',
      partitionKey: { name: 'spaceId', type: dynamodb.AttributeType.STRING },
      sortKey: { name: 'slotStart', type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
      timeToLiveAttribute: 'ttl',
      // Freed slots are picked up from this stream and offered to the waitlist.
      stream: dynamodb.StreamViewType.NEW_AND_OLD_IMAGES,
    });

    // Partition "<spaceId>#<date>"; sort key orders the queue by arrival.
    const waitlistTable = new dynamodb.Table(this, 'WaitlistTable', {
      tableName: 'SpaceBook-Waitlist',
      partitionKey: { name: 'spaceDate', type: dynamodb.AttributeType.STRING },
      sortKey: { name: 'sk', type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    waitlistTable.addGlobalSecondaryIndex({
      indexName: 'UserIndex',
      partitionKey: { name: 'userId', type: dynamodb.AttributeType.STRING },
      sortKey: { name: 'waitlistId', type: dynamodb.AttributeType.STRING },
    });

    // Sparse: only bookings still waiting for a deadline carry these attributes. The reconciler
    // queries it for deadlines that have passed.
    bookingTable.addGlobalSecondaryIndex({
      indexName: 'DeadlineIndex',
      partitionKey: { name: 'deadlineDay', type: dynamodb.AttributeType.STRING },
      sortKey: { name: 'deadlineAt', type: dynamodb.AttributeType.STRING },
      projectionType: dynamodb.ProjectionType.KEYS_ONLY,
    });

    // What each user currently holds: one item per (user, day) and one per user. Written in the
    // same transaction as the booking, which is what makes the per-user limits exact.
    const limitsTable = new dynamodb.Table(this, 'UserLimitsTable', {
      tableName: 'SpaceBook-UserLimits',
      partitionKey: { name: 'userId', type: dynamodb.AttributeType.STRING },
      sortKey: { name: 'scope', type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
      timeToLiveAttribute: 'ttl',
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
      autoDeleteObjects: !sharedRole, // the clean-up helper needs a role of its own
      cors: [
        {
          allowedHeaders: ['*'],
          allowedMethods: [s3.HttpMethods.PUT, s3.HttpMethods.GET, s3.HttpMethods.POST, s3.HttpMethods.HEAD],
          allowedOrigins: webOrigins, // photos are uploaded from the web app's pages
          exposedHeaders: ['ETag'],
          maxAge: 3600,
        },
      ],
    });

    // ────────────────────────────────────────────
    // Secret keys
    // ────────────────────────────────────────────
    // Generated by CloudFormation, so they never appear in the code, the template or a function's
    // configuration. Each is readable only by the functions that are granted it below.

    // Signs the tokens issued at sign-in. Only the login function and the authorizer read it.
    const tokenKey = new secretsmanager.Secret(this, 'TokenSigningKey', {
      description: 'SpaceBook: signs sign-in tokens',
      generateSecretString: { passwordLength: 64, excludePunctuation: true },
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    // The check-in codes on the room displays are derived from this one.
    const checkinKey = new secretsmanager.Secret(this, 'CheckinCodeKey', {
      description: 'SpaceBook: derives the check-in codes shown on room displays',
      generateSecretString: { passwordLength: 64, excludePunctuation: true },
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    // ────────────────────────────────────────────
    // Lambda Helpers
    // ────────────────────────────────────────────

    // All functions ship the whole services/ directory, so they can share services/common.
    const servicesCode = lambda.Code.fromAsset(path.join(__dirname, '..', 'services'), {
      exclude: ['**/__pycache__', '**/*.pyc'],
    });

    // Memory also sets the CPU share. Measured on AWS (bench/results/aws/cold-start.json): at
    // 512 MB a booking takes 12 ms against 32 ms at 256 MB, so it costs less per request as well;
    // 1,024 MB is barely faster and costs more. -c functionMemory=... changes it for every
    // function that does not ask for more.
    const defaultMemory = Number(this.node.tryGetContext('functionMemory') ?? 512);

    const createPythonLambda = (
      name: string,
      servicePath: string,
      handler: string,
      envVars: Record<string, string>,
      memorySize: number = defaultMemory,
    ): lambda.Function => {
      return new lambda.Function(this, name, {
        runtime: lambda.Runtime.PYTHON_3_12,
        code: servicesCode,
        handler: `${servicePath}.${handler}`,
        role: sharedRole,
        timeout: cdk.Duration.seconds(15),
        memorySize,
        environment: {
          VENUE_TIMEZONE: venueTimezone,
          WEB_ORIGINS: webOrigins.join(','), // which pages may read a function's answer
          ...envVars,
        },
      });
    };

    // ────────────────────────────────────────────
    // User Service Lambdas
    // ────────────────────────────────────────────

    const verificationEnv = { REQUIRE_VERIFIED_EMAIL: String(requireVerifiedEmail) };
    const userEnv: Record<string, string> = {
      USERS_TABLE: usersTable.tableName,
      ...verificationEnv,
      ...(mailFrom ? { MAIL_FROM: mailFrom } : {}),
    };

    // Hashing a password is deliberately expensive, and a function's CPU share follows its
    // memory setting: the four functions that hash get 1 GB so a sign-in is not slow.
    const hashingMemory = 1024;
    const registerFn = createPythonLambda('RegisterFn', 'user', 'register.handler', userEnv, hashingMemory);
    const loginFn = createPythonLambda('LoginFn', 'user', 'login.handler', userEnv, hashingMemory);
    const getProfileFn = createPythonLambda('GetProfileFn', 'user', 'get_profile.handler', userEnv);
    const updateUserFn = createPythonLambda('UpdateUserFn', 'user', 'update_user.handler', userEnv, hashingMemory);

    usersTable.grantReadWriteData(registerFn);
    usersTable.grantReadWriteData(loginFn); // counts sign-in attempts, upgrades old password hashes
    usersTable.grantReadData(getProfileFn);
    usersTable.grantReadWriteData(updateUserFn);

    // A forgotten password and a confirmed address: links by mail, used up with one of these.
    const requestResetFn = createPythonLambda('RequestResetFn', 'user', 'request_reset.handler', userEnv);
    const confirmResetFn = createPythonLambda('ConfirmResetFn', 'user', 'confirm_reset.handler', userEnv, hashingMemory);
    const verifyEmailFn = createPythonLambda('VerifyEmailFn', 'user', 'verify_email.handler', userEnv);
    const resendVerificationFn = createPythonLambda('ResendVerificationFn', 'user', 'resend_verification.handler', userEnv);
    for (const fn of [requestResetFn, confirmResetFn, verifyEmailFn, resendVerificationFn]) {
      usersTable.grantReadWriteData(fn);
    }

    // The four functions that send mail may send it from the configured address and no other.
    // (The resource is not narrowed to the sender's identity: while an SES account is in the
    // sandbox, the recipient's identity is checked too.)
    if (mailFrom) {
      for (const fn of [registerFn, updateUserFn, requestResetFn, resendVerificationFn]) {
        fn.addToRolePolicy(new iam.PolicyStatement({
          actions: ['ses:SendEmail'],
          resources: ['*'],
          conditions: { StringEquals: { 'ses:FromAddress': mailFrom } },
        }));
      }
    }

    loginFn.addEnvironment('AUTH_SECRET_ARN', tokenKey.secretArn);
    tokenKey.grantRead(loginFn);

    // Checks the token on every route that is not explicitly public (see the API section).
    const authorizerFn = createPythonLambda('AuthorizerFn', 'user', 'authorizer.handler', {
      USERS_TABLE: usersTable.tableName,
      AUTH_SECRET_ARN: tokenKey.secretArn,
    });
    usersTable.grantReadData(authorizerFn);
    tokenKey.grantRead(authorizerFn);

    // ────────────────────────────────────────────
    // Space Service Lambdas
    // ────────────────────────────────────────────

    const spaceEnv = {
      TABLE_NAME: spacesTable.tableName,
      SPACES_TABLE: spacesTable.tableName,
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
    spacesTable.grantReadData(getUploadUrlFn); // checks who manages the space

    // Turns proof of presence on for a space and hands out the key for its display.
    const presenceFn = createPythonLambda('SpacePresenceFn', 'space', 'presence.handler', {
      ...spaceEnv,
      CHECKIN_KEY_ARN: checkinKey.secretArn,
    });
    spacesTable.grantReadWriteData(presenceFn);
    checkinKey.grantRead(presenceFn);
    photosBucket.grantRead(getSpaceFn);
    photosBucket.grantRead(listSpacesFn);
    
    // ────────────────────────────────────────────
    // Bookings Service Lambdas
    // ────────────────────────────────────────────
    const bookingEnv = {
      TABLE_NAME: bookingTable.tableName,
      BOOKINGS_TABLE: bookingTable.tableName,
      SLOTS_TABLE: slotsTable.tableName,
      WAITLIST_TABLE: waitlistTable.tableName,
      SPACES_TABLE: spacesTable.tableName,
      LIMITS_TABLE: limitsTable.tableName,
      ENFORCE_CHECKIN_WINDOW: 'true',
    };

    const createBookingFn = createPythonLambda('CreateBookingFn', 'booking', 'create_booking.handler', bookingEnv);
    const getBookingFn = createPythonLambda('GetBookingFn', 'booking', 'get_booking.handler', bookingEnv);
    const listBookingsFn = createPythonLambda('ListBookingsFn', 'booking', 'list_bookings.handler', bookingEnv);
    const cancelBookingFn = createPythonLambda('CancelBookingFn', 'booking', 'cancel_booking.handler', bookingEnv);
    const checkInFn = createPythonLambda('checkInFn', 'booking', 'check_in.handler', bookingEnv);
    const dismissNotificationFn = createPythonLambda('DismissNotificationFn', 'booking', 'dismiss_notification.handler', bookingEnv);
    const confirmOfferFn = createPythonLambda('ConfirmOfferFn', 'booking', 'confirm_offer.handler', bookingEnv);
    const availabilityFn = createPythonLambda('AvailabilityFn', 'booking', 'availability.handler', bookingEnv);
    const myLimitsFn = createPythonLambda('MyLimitsFn', 'booking', 'my_limits.handler', bookingEnv);

    // Creating a booking writes the booking and its slots in one transaction.
    bookingTable.grantReadWriteData(createBookingFn)
    slotsTable.grantReadWriteData(createBookingFn)
    spacesTable.grantReadData(createBookingFn)
    bookingTable.grantReadData(getBookingFn)
    bookingTable.grantReadData(listBookingsFn)
    // Cancelling (or declining an offer) frees the slots and closes the waitlist entry.
    bookingTable.grantReadWriteData(cancelBookingFn)
    slotsTable.grantReadWriteData(cancelBookingFn)
    waitlistTable.grantReadWriteData(cancelBookingFn)
    bookingTable.grantReadWriteData(checkInFn)
    // Checking in reads whether the space asks for the code on its display, and verifies it.
    spacesTable.grantReadData(checkInFn)
    checkInFn.addEnvironment('CHECKIN_KEY_ARN', checkinKey.secretArn);
    checkinKey.grantRead(checkInFn);
    // Bookings that begin or end change what their owner holds, in the same transaction.
    for (const fn of [createBookingFn, cancelBookingFn, confirmOfferFn]) {
      limitsTable.grantReadWriteData(fn);
    }
    limitsTable.grantReadData(myLimitsFn)
    // Where a confirmed email address is required, booking reads the caller's account to see it.
    createBookingFn.addEnvironment('USERS_TABLE', usersTable.tableName);
    createBookingFn.addEnvironment('REQUIRE_VERIFIED_EMAIL', verificationEnv.REQUIRE_VERIFIED_EMAIL);
    usersTable.grantReadData(createBookingFn);
    bookingTable.grantReadWriteData(dismissNotificationFn)
    bookingTable.grantReadWriteData(confirmOfferFn)
    waitlistTable.grantReadWriteData(confirmOfferFn)
    slotsTable.grantReadData(availabilityFn)

    // ────────────────────────────────────────────
    // Waitlist Service Lambdas
    // ────────────────────────────────────────────
    const joinWaitlistFn = createPythonLambda('JoinWaitlistFn', 'waitlist', 'join.handler', bookingEnv);
    const listWaitlistFn = createPythonLambda('ListWaitlistFn', 'waitlist', 'list_entries.handler', bookingEnv);
    const leaveWaitlistFn = createPythonLambda('LeaveWaitlistFn', 'waitlist', 'leave.handler', bookingEnv);
    const promoteWaitlistFn = createPythonLambda('PromoteWaitlistFn', 'waitlist', 'promote.handler', bookingEnv);

    for (const fn of [joinWaitlistFn, leaveWaitlistFn, promoteWaitlistFn]) {
      waitlistTable.grantReadWriteData(fn);
      bookingTable.grantReadWriteData(fn);
      slotsTable.grantReadWriteData(fn);
      limitsTable.grantReadWriteData(fn);
    }
    spacesTable.grantReadData(joinWaitlistFn);
    waitlistTable.grantReadData(listWaitlistFn);
    // Joining a waitlist is refused like booking where a confirmed email address is required.
    joinWaitlistFn.addEnvironment('USERS_TABLE', usersTable.tableName);
    joinWaitlistFn.addEnvironment('REQUIRE_VERIFIED_EMAIL', verificationEnv.REQUIRE_VERIFIED_EMAIL);
    usersTable.grantReadData(joinWaitlistFn);

    // Records that still fail after the retries go here instead of blocking the stream.
    const streamDLQ = new sqs.Queue(this, 'StreamDLQ', {
      queueName: 'SpaceBook-StreamDLQ',
      retentionPeriod: cdk.Duration.days(14),
    });

    // Both stream consumers start at the oldest record, not the newest: a new event source
    // mapping takes a minute or two to start reading, and with LATEST whatever was written in
    // that window is never delivered. Reprocessing is harmless because the handlers are idempotent.
    // CloudFormation can not change the starting position of an existing mapping in place; a
    // stack first deployed with LATEST keeps it with `-c streamStart=LATEST` until the mappings
    // are removed in one deployment and added back in the next.
    const streamStart = this.node.tryGetContext('streamStart') === 'LATEST'
      ? lambda.StartingPosition.LATEST
      : lambda.StartingPosition.TRIM_HORIZON;
    promoteWaitlistFn.addEventSource(
      new lambdaEventSources.DynamoEventSource(slotsTable, {
        startingPosition: streamStart,
        batchSize: 25,
        bisectBatchOnError: true,
        retryAttempts: 10,
        onFailure: new lambdaEventSources.SqsDlq(streamDLQ),
      })
    );
    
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
    // Booking lifecycle: one timer per deadline
    // ────────────────────────────────────────────
    // Replaces the function that scanned the whole Bookings table every two minutes.

    const scheduleGroup = new scheduler.CfnScheduleGroup(this, 'DeadlineScheduleGroup', {
      name: 'spacebook',
    });

    const lifecycleEnv = { ...bookingEnv, SCHEDULE_GROUP: 'spacebook' };

    // Runs when a timer fires: no-show release, session end, or offer expiry.
    const deadlineFn = createPythonLambda('DeadlineFn', 'lifecycle', 'deadline.handler', lifecycleEnv);

    // Reads every committed status change, publishes its events and arms the timers.
    const onBookingChangeFn = createPythonLambda('OnBookingChangeFn', 'lifecycle', 'on_booking_change.handler', lifecycleEnv);

    // Applies deadlines whose timer never fired. Normally finds nothing.
    const sweepFn = createPythonLambda('DeadlineSweepFn', 'lifecycle', 'sweep.handler', lifecycleEnv);
    new events.Rule(this, 'DeadlineSweepSchedule', {
      schedule: events.Schedule.rate(cdk.Duration.minutes(5)),
      targets: [new targets.LambdaFunction(sweepFn)],
    });

    for (const fn of [deadlineFn, onBookingChangeFn, sweepFn]) {
      bookingTable.grantReadWriteData(fn);
      slotsTable.grantReadWriteData(fn);
      waitlistTable.grantReadWriteData(fn);
      limitsTable.grantReadWriteData(fn);
    }

    // The role EventBridge Scheduler assumes to invoke the deadline function.
    const schedulerRole: iam.IRole = sharedRole ?? new iam.Role(this, 'DeadlineSchedulerRole', {
      assumedBy: new iam.ServicePrincipal('scheduler.amazonaws.com'),
    });
    deadlineFn.grantInvoke(schedulerRole);

    onBookingChangeFn.addEnvironment('DEADLINE_FUNCTION_ARN', deadlineFn.functionArn);
    onBookingChangeFn.addEnvironment('SCHEDULER_ROLE_ARN', schedulerRole.roleArn);
    onBookingChangeFn.addToRolePolicy(new iam.PolicyStatement({
      actions: ['scheduler:CreateSchedule', 'scheduler:DeleteSchedule'],
      resources: [`arn:${this.partition}:scheduler:${this.region}:${this.account}:schedule/${scheduleGroup.name}/*`],
    }));
    onBookingChangeFn.addToRolePolicy(new iam.PolicyStatement({
      actions: ['iam:PassRole'],
      resources: [schedulerRole.roleArn],
    }));
    onBookingChangeFn.node.addDependency(scheduleGroup);

    onBookingChangeFn.addEventSource(
      new lambdaEventSources.DynamoEventSource(bookingTable, {
        startingPosition: streamStart,
        batchSize: 25,
        bisectBatchOnError: true,
        reportBatchItemFailures: true,
        retryAttempts: 10,
        onFailure: new lambdaEventSources.SqsDlq(streamDLQ),
      })
    );

    // ────────────────────────────────────────────
    // Analytics Service
    // ────────────────────────────────────────────

    const analyticsTable = new dynamodb.Table(this, 'AnalyticsTable', {
      tableName: 'SpaceBook-Analytics',
      partitionKey: { name: 'metricType', type: dynamodb.AttributeType.STRING },
      sortKey: { name: 'metricKey', type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
      timeToLiveAttribute: 'expiresAt', // "already counted" markers expire after 30 days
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
      new lambdaEventSources.SqsEventSource(analyticsQueue, {
        batchSize: 10,
        reportBatchItemFailures: true,
        // Every event updates the same summary item; a few consumers keep conflicts low.
        maxConcurrency: 5,
      })
    );

    // Booking events are published from the Bookings stream consumer, review events by the
    // review function.
    analyticsEventsTopic.grantPublish(onBookingChangeFn);
    analyticsEventsTopic.grantPublish(createReviewFn);
    onBookingChangeFn.addEnvironment('SNS_TOPIC_ARN', analyticsEventsTopic.topicArn);
    createReviewFn.addEnvironment('SNS_TOPIC_ARN', analyticsEventsTopic.topicArn);

    // ────────────────────────────────────────────
    // API Gateway
    // ────────────────────────────────────────────

    // The authorizer runs before the function behind a route and passes the caller's id and
    // role on to it. Its answer is cached per token, so it runs once per user every few minutes.
    const authorizer = new apigateway.TokenAuthorizer(this, 'ApiAuthorizer', {
      handler: authorizerFn,
      identitySource: apigateway.IdentitySource.header('Authorization'),
      resultsCacheTtl: cdk.Duration.minutes(5),
    });

    const api = new apigateway.RestApi(this, 'SpacebookApi', {
      restApiName: 'SpaceBook API',
      cloudWatchRole: !sharedRole,
      defaultCorsPreflightOptions: {
        allowOrigins: webOrigins,
        allowMethods: apigateway.Cors.ALL_METHODS,
        allowHeaders: ['Content-Type', 'Authorization', 'Idempotency-Key'],
      },
      // Every route needs a signed-in user unless it says otherwise: a route added later is
      // protected without anyone having to remember to protect it.
      defaultMethodOptions: {
        authorizer,
        authorizationType: apigateway.AuthorizationType.CUSTOM,
      },
      deployOptions: {
        // Each attempt costs a password hash; this bounds what a flood of them can cost.
        methodOptions: {
          '/users/login/POST': { throttlingRateLimit: 20, throttlingBurstLimit: 40 },
          '/users/register/POST': { throttlingRateLimit: 20, throttlingBurstLimit: 40 },
          '/users/password-reset/confirm/POST': { throttlingRateLimit: 20, throttlingBurstLimit: 40 },
          '/users/verify-email/POST': { throttlingRateLimit: 20, throttlingBurstLimit: 40 },
          // Every request for a reset link keeps a function busy for a fixed second (so that
          // its duration says nothing), which makes a flood of them costlier than the others.
          '/users/password-reset/POST': { throttlingRateLimit: 5, throttlingBurstLimit: 10 },
        },
      },
    });

    // Answers that API Gateway produces itself (a rejected token, throttling) do not pass
    // through a function, so they need the CORS header added here or the browser hides them.
    // A gateway response can only carry a fixed value, so with several origins it names the
    // first: pages from the others can not read these answers.
    for (const [name, type] of [
      ['Default4xx', apigateway.ResponseType.DEFAULT_4XX],
      ['Default5xx', apigateway.ResponseType.DEFAULT_5XX],
    ] as const) {
      api.addGatewayResponse(name, {
        type,
        responseHeaders: {
          'Access-Control-Allow-Origin': `'${webOrigins[0]}'`,
          'Access-Control-Allow-Headers': "'Content-Type,Authorization,Idempotency-Key'",
        },
      });
    }

    // The few routes anyone may call: signing up, signing in, using a link from a mail, and browsing.
    const open: apigateway.MethodOptions = { authorizationType: apigateway.AuthorizationType.NONE };

    // /users
    const usersResource = api.root.addResource('users');
    usersResource.addResource('register').addMethod('POST', new apigateway.LambdaIntegration(registerFn), open);
    usersResource.addResource('login').addMethod('POST', new apigateway.LambdaIntegration(loginFn), open);
    // Whoever forgot a password can not sign in, and a link may be opened on a device that is not signed in.
    const passwordReset = usersResource.addResource('password-reset');
    passwordReset.addMethod('POST', new apigateway.LambdaIntegration(requestResetFn), open);
    passwordReset.addResource('confirm').addMethod('POST', new apigateway.LambdaIntegration(confirmResetFn), open);
    const verifyEmail = usersResource.addResource('verify-email');
    verifyEmail.addMethod('POST', new apigateway.LambdaIntegration(verifyEmailFn), open);
    verifyEmail.addResource('resend').addMethod('POST', new apigateway.LambdaIntegration(resendVerificationFn));
    const singleUser = usersResource.addResource('{userId}');
    singleUser.addMethod('GET', new apigateway.LambdaIntegration(getProfileFn));
    singleUser.addMethod('PUT', new apigateway.LambdaIntegration(updateUserFn));

    // /spaces
    const spacesResource = api.root.addResource('spaces');
    spacesResource.addMethod('GET', new apigateway.LambdaIntegration(listSpacesFn), open);
    spacesResource.addMethod('POST', new apigateway.LambdaIntegration(createSpaceFn));

    const singleSpace = spacesResource.addResource('{spaceId}');
    singleSpace.addMethod('GET', new apigateway.LambdaIntegration(getSpaceFn), open);
    singleSpace.addMethod('PUT', new apigateway.LambdaIntegration(updateSpaceFn));
    singleSpace.addMethod('DELETE', new apigateway.LambdaIntegration(deleteSpaceFn));

    singleSpace.addResource('upload-url').addMethod('GET', new apigateway.LambdaIntegration(getUploadUrlFn));
    singleSpace.addResource('availability').addMethod('GET', new apigateway.LambdaIntegration(availabilityFn), open);
    singleSpace.addResource('presence').addMethod('PUT', new apigateway.LambdaIntegration(presenceFn));

    // /bookings
    const bookingsResource = api.root.addResource('bookings');
    bookingsResource.addMethod('GET', new apigateway.LambdaIntegration(listBookingsFn));
    bookingsResource.addMethod('POST', new apigateway.LambdaIntegration(createBookingFn));

    const singleBooking = bookingsResource.addResource('{bookingId}');
    singleBooking.addMethod('GET', new apigateway.LambdaIntegration(getBookingFn))
    singleBooking.addResource('cancel').addMethod('PUT', new apigateway.LambdaIntegration(cancelBookingFn) )
    singleBooking.addResource('checkin').addMethod('PUT', new apigateway.LambdaIntegration(checkInFn));
    singleBooking.addResource('dismiss').addMethod('PUT', new apigateway.LambdaIntegration(dismissNotificationFn));
    singleBooking.addResource('confirm').addMethod('PUT', new apigateway.LambdaIntegration(confirmOfferFn));

    // /waitlist
    const waitlistResource = api.root.addResource('waitlist');
    waitlistResource.addMethod('GET', new apigateway.LambdaIntegration(listWaitlistFn));
    waitlistResource.addMethod('POST', new apigateway.LambdaIntegration(joinWaitlistFn));
    waitlistResource.addResource('{waitlistId}').addMethod('DELETE', new apigateway.LambdaIntegration(leaveWaitlistFn));

    // /limits
    api.root.addResource('limits').addMethod('GET', new apigateway.LambdaIntegration(myLimitsFn));

    // /reviews
    const reviewsResource = api.root.addResource('reviews');
    reviewsResource.addMethod('GET', new apigateway.LambdaIntegration(listReviewsFn), open);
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
