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
    sql='SELECT locality, region, candidates_surveyed, mean_skill_readiness_score, pct_high_or_very_high_job_readiness, pct_critical_or_marginal_financial_constraint, predicted_training_uptake_rate, top_3_preferred_sectors, top_3_preferred_roles, most_common_barrier_cluster, area_insight FROM tbl_analytics_area_insights_dev WHERE LOWER(region) = LOWER(:r) LIMIT 3',
    parameters=[{'name':'r','value':{'stringValue':'Khar West'}}],
    includeResultMetadata=True,
)
cols = [c['label'] for c in resp['columnMetadata']]
for row in resp['records']:
    for col, cell in zip(cols, row):
        val = next(iter(cell.values()))
        print(f'{col}: {repr(val)}')
    print('---')
