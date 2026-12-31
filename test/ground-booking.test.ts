import * as cdk from 'aws-cdk-lib';
import { Template } from 'aws-cdk-lib/assertions';
import { GroundBookingStack } from '../lib/ground-booking-stack';

describe('GroundBookingStack', () => {
  const template = Template.fromStack(new GroundBookingStack(new cdk.App(), 'Test', { adminToken: 'test-token-123456' }));

  test('creates the Lambda, two tables and a public URL', () => {
    template.hasResourceProperties('AWS::Lambda::Function', { Runtime: 'python3.12', Handler: 'booking.lambda_handler' });
    template.resourceCountIs('AWS::DynamoDB::Table', 2);
    template.hasResourceProperties('AWS::Lambda::Url', { AuthType: 'NONE' });
  });

  test('rejects a short admin token', () => {
    expect(() => new GroundBookingStack(new cdk.App(), 'A', { adminToken: 'short' })).toThrow(/adminToken/);
  });
});
