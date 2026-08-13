import boto3, os
from dotenv import load_dotenv
load_dotenv()
client = boto3.client('rds-data', region_name=os.getenv('AWS_REGION'),
    aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID'),
    aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY'))
resp = client.execute_statement(
    resourceArn=os.getenv('AWS_CLUSTER_ARN'), secretArn=os.getenv('AWS_SECRET_ARN'),
    database=os.getenv('AWS_DB_NAME'),
    sql='SELECT DISTINCT territory_name FROM tbl_analytics_dataset_dev LIMIT 20',
    includeResultMetadata=True)
for row in resp['records']:
    print(row[0].get('stringValue','NULL'))
