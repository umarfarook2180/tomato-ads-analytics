select click_id, restaurant_id, customer_id, click_ts, campaign_id, cost_inr, platform
from read_csv('{{RAW}}/ad_clicks.csv', header = true, auto_detect = true, sample_size = -1)
