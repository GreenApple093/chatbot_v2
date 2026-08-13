import boto3, os
from dotenv import load_dotenv
load_dotenv()
client = boto3.client('rds-data', region_name=os.getenv('AWS_REGION'),
    aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID'),
    aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY'))
resp = client.execute_statement(
    resourceArn=os.getenv('AWS_CLUSTER_ARN'), secretArn=os.getenv('AWS_SECRET_ARN'),
    database=os.getenv('AWS_DB_NAME'),
    sql="SELECT territory_name, street_and_locality_name, district, state, COUNT(*) as n FROM tbl_analytics_dataset_dev WHERE territory_name = 'Territory 1' GROUP BY territory_name, street_and_locality_name, district, state LIMIT 5",
    includeResultMetadata=True)
cols = [c['label'] for c in resp['columnMetadata']]
for row in resp['records']:
    vals = [next(iter(c.values())) if c else None for c in row]
    print(dict(zip(cols, vals)))
