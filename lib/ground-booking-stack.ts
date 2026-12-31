import * as cdk from 'aws-cdk-lib';
import { Construct } from 'constructs';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as logs from 'aws-cdk-lib/aws-logs';
import * as path from 'path';

export interface GroundBookingStackProps extends cdk.StackProps {
  /** Secret required (header x-admin-token) for staff actions. */
  adminToken: string;
}

export class GroundBookingStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props: GroundBookingStackProps) {
    super(scope, id, props);

    if (!props.adminToken || props.adminToken.length < 12) {
      throw new Error('adminToken is required (min 12 chars). Deploy with: -c adminToken=<your-secret>');
    }

    // Tables are retained on stack deletion to protect the data.
    const makeTable = (id: string, name: string, key: string) =>
      new dynamodb.Table(this, id, {
        tableName: name,
        partitionKey: { name: key, type: dynamodb.AttributeType.STRING },
        billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
        removalPolicy: cdk.RemovalPolicy.RETAIN,
      });
    const grounds = makeTable('GroundsTable', 'ground-booking-grounds', 'id');
    // One item per ground, date and hour, so an hour can only be taken once.
    const bookings = makeTable('BookingsTable', 'ground-booking-bookings', 'slot_id');

    const fn = new lambda.Function(this, 'AppLambda', {
      functionName: 'ground-booking-lambda',
      runtime: lambda.Runtime.PYTHON_3_12,
      handler: 'booking.lambda_handler',
      code: lambda.Code.fromAsset(path.join(__dirname, '..', 'lambdas'), { exclude: ['__pycache__'] }),
      timeout: cdk.Duration.seconds(20),
      memorySize: 256,
      logGroup: new logs.LogGroup(this, 'AppLogGroup', {
        retention: logs.RetentionDays.ONE_MONTH,
        removalPolicy: cdk.RemovalPolicy.DESTROY,
      }),
      environment: {
        ADMIN_TOKEN: props.adminToken,
        GROUNDS_TABLE_NAME: grounds.tableName,
        BOOKINGS_TABLE_NAME: bookings.tableName,
      },
    });
    grounds.grantReadWriteData(fn);
    bookings.grantReadWriteData(fn);

    const fnUrl = fn.addFunctionUrl({ authType: lambda.FunctionUrlAuthType.NONE });
    new cdk.CfnOutput(this, 'AppUrl', { value: fnUrl.url });
  }
}
