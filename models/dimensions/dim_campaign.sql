select campaign_id, restaurant_id, start_date, end_date, cpc_bid_inr, daily_budget_inr, objective,
       date_diff('day', start_date, end_date) + 1 as scheduled_days
from stg_campaigns
