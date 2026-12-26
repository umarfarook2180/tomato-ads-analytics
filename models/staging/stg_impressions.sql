select campaign_id, date as impression_date, impressions, viewable_impressions
from read_csv('{{RAW}}/ad_impressions.csv', header = true, auto_detect = true, sample_size = -1)
