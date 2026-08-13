import boto3, os
from dotenv import load_dotenv
load_dotenv()
client = boto3.client('rds-data', region_name=os.getenv('AWS_REGION'),
    aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID'),
    aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY'))

def q(sql):
    resp = client.execute_statement(
        resourceArn=os.getenv('AWS_CLUSTER_ARN'), secretArn=os.getenv('AWS_SECRET_ARN'),
        database=os.getenv('AWS_DB_NAME'), sql=sql, includeResultMetadata=True)
    cols = [c['label'] for c in resp['columnMetadata']]
    types = [c['typeName'] for c in resp['columnMetadata']]
    print(list(zip(cols, types)))
    for row in resp['records'][:3]:
        print([next(iter(c.values())) if c else None for c in row])
    print()

print('=== candidate columns ===')
q("SELECT job_readiness_label, gig_readiness_label, digital_readiness_tier, financial_situation_label FROM tbl_analytics_dataset_dev LIMIT 3")

print('=== institute is_h_west_ward ===')
q("SELECT is_h_west_ward FROM tbl_institutes_cleaned_dev LIMIT 5")