import boto3, os
from dotenv import load_dotenv
load_dotenv()

client = boto3.client('rds-data', region_name=os.getenv('AWS_REGION'),
    aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID'),
    aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY'))

resp = client.execute_statement(
    resourceArn=os.getenv('AWS_CLUSTER_ARN'),
    secretArn=os.getenv('AWS_SECRET_ARN'),
    database=os.getenv('AWS_DB_NAME'),
    sql='SELECT DISTINCT region FROM tbl_analytics_area_insights_dev ORDER BY region',
    includeResultMetadata=True,
)
print('=== REGIONS ===')
for row in resp['records']:
    print(row[0].get('stringValue','NULL'))

resp2 = client.execute_statement(
    resourceArn=os.getenv('AWS_CLUSTER_ARN'),
    secretArn=os.getenv('AWS_SECRET_ARN'),
    database=os.getenv('AWS_DB_NAME'),
    sql='SELECT region, COUNT(*) as total FROM tbl_analytics_area_insights_dev GROUP BY region ORDER BY region',
    includeResultMetadata=True,
)
print()
print('=== COUNT BY REGION ===')
for row in resp2['records']:
    region = row[0].get('stringValue','NULL')
    count = row[1].get('longValue','')
    print(f'{region}: {count} localities')
