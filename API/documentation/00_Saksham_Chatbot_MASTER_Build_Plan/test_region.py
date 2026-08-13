import boto3, os
from dotenv import load_dotenv
load_dotenv()

client = boto3.client('rds-data', region_name=os.getenv('AWS_REGION'),
    aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID'),
    aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY'))

try:
    resp = client.execute_statement(
        resourceArn=os.getenv('AWS_CLUSTER_ARN'),
        secretArn=os.getenv('AWS_SECRET_ARN'),
        database=os.getenv('AWS_DB_NAME'),
        sql='SELECT region, SUM(candidates_surveyed) AS total_candidates, AVG(mean_skill_readiness_score) AS avg_skill_readiness FROM tbl_analytics_area_insights_dev WHERE LOWER(region) = LOWER(:region) GROUP BY region LIMIT 1',
        parameters=[{'name': 'region', 'value': {'stringValue': 'Khar West'}}],
        includeResultMetadata=True,
    )
    print('OK:', resp['records'])
except Exception as e:
    print('ERROR:', e)
