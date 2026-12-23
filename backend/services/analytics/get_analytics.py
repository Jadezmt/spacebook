import json
import os
from collections import defaultdict
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key as DKey

from common.http import with_cors

dynamodb = boto3.resource("dynamodb")
analytics_table = dynamodb.Table(os.environ["ANALYTICS_TABLE_NAME"])

CORS_HEADERS = {
    "Access-Control-Allow-Headers": "Content-Type,Authorization",
    "Content-Type": "application/json",
}


def decimal_default(obj):
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    raise TypeError


def query_by_type(metric_type, **kwargs):
    items = []
    key_cond = DKey("metricType").eq(metric_type)
    if "sk_condition" in kwargs:
        key_cond = key_cond & kwargs.pop("sk_condition")
    resp = analytics_table.query(KeyConditionExpression=key_cond, **kwargs)
    items.extend(resp.get("Items", []))
    while "LastEvaluatedKey" in resp:
        resp = analytics_table.query(
            KeyConditionExpression=key_cond,
            ExclusiveStartKey=resp["LastEvaluatedKey"],
            **kwargs,
        )
        items.extend(resp.get("Items", []))
    return items


@with_cors
def handler(event, context):
    try:
        # Who is asking comes from the API's authorizer, which read the role from the Users table.
        caller = (event.get("requestContext") or {}).get("authorizer") or {}

        if caller.get("role") != "admin":
            return {
                "statusCode": 403,
                "headers": CORS_HEADERS,
                "body": json.dumps({"error": "Admin access required"}),
            }

        summary_resp = analytics_table.get_item(
            Key={"metricType": "SUMMARY", "metricKey": "ALL"}
        )
        global_data = summary_resp.get("Item", {})

        space_records_raw = query_by_type("SPACE")
        timeslot_records = query_by_type("TIMESLOT")
        dow_records = query_by_type("DAYOFWEEK")
        heatmap_records = query_by_type("HEATMAP")
        date_records = query_by_type("DATE")
        user_records = query_by_type("USER")
        spacedate_records = query_by_type("SPACEDATE")

        global_stats = {
            "totalBookings": int(global_data.get("totalBookings", 0)),
            "totalCheckIns": int(global_data.get("totalCheckIns", 0)),
            "totalCancellations": int(global_data.get("totalCancellations", 0)),
            "totalReleased": int(global_data.get("totalReleased", 0)),
            "totalCompleted": int(global_data.get("totalCompleted", 0)),
            "totalReviews": int(global_data.get("totalReviews", 0)),
            # Waitlist: offers made for freed slots, and how they ended.
            "totalOffers": int(global_data.get("totalOffers", 0)),
            "totalOffersAccepted": int(global_data.get("totalOffersAccepted", 0)),
            "totalOffersExpired": int(global_data.get("totalOffersExpired", 0)),
            "totalOffersDeclined": int(global_data.get("totalOffersDeclined", 0)),
        }

        spaces = []
        for rec in space_records_raw:
            sid = rec["metricKey"]
            total = int(rec.get("totalBookings", 0))
            check_ins = int(rec.get("totalCheckIns", 0))
            cancellations = int(rec.get("totalCancellations", 0))
            released = int(rec.get("totalReleased", 0))
            reviews = int(rec.get("totalReviews", 0))
            rating_sum = int(rec.get("totalRatingSum", 0))
            spaces.append({
                "spaceId": sid,
                "spaceName": rec.get("spaceName", "Unknown"),
                "spaceType": rec.get("spaceType", ""),
                "totalBookings": total,
                "totalCheckIns": check_ins,
                "totalCancellations": cancellations,
                "totalReleased": released,
                "totalCompleted": int(rec.get("totalCompleted", 0)),
                "totalReviews": reviews,
                "checkInRate": round(check_ins / total, 2) if total > 0 else 0,
                "cancellationRate": round(cancellations / total, 2) if total > 0 else 0,
                "noShowRate": round(released / total, 2) if total > 0 else 0,
                "avgRating": round(rating_sum / reviews, 1) if reviews > 0 else 0,
            })
        spaces.sort(key=lambda s: s["totalBookings"], reverse=True)

        timeslot_list = [
            {
                "timeSlot": rec["metricKey"],
                "totalBookings": int(rec.get("totalBookings", 0)),
            }
            for rec in timeslot_records
        ]
        timeslot_list.sort(key=lambda t: t["timeSlot"])

        dow_list = [
            {
                "dayOfWeek": int(rec["metricKey"]),
                "totalBookings": int(rec.get("totalBookings", 0)),
            }
            for rec in dow_records
        ]
        dow_list.sort(key=lambda d: d["dayOfWeek"])

        heatmap_list = []
        for rec in heatmap_records:
            parts = rec["metricKey"].split("#")
            if len(parts) == 2:
                heatmap_list.append({
                    "dayOfWeek": int(parts[0]),
                    "hour": int(parts[1]),
                    "totalBookings": int(rec.get("totalBookings", 0)),
                })
        heatmap_list.sort(key=lambda h: (h["dayOfWeek"], h["hour"]))

        date_list = [
            {
                "date": rec["metricKey"],
                "totalBookings": int(rec.get("totalBookings", 0)),
                "totalCancellations": int(rec.get("totalCancellations", 0)),
                "totalCheckIns": int(rec.get("totalCheckIns", 0)),
            }
            for rec in date_records
        ]
        date_list.sort(key=lambda d: d["date"])

        user_list = [
            {
                "userId": rec["metricKey"],
                "totalBookings": int(rec.get("totalBookings", 0)),
                "totalCheckIns": int(rec.get("totalCheckIns", 0)),
                "totalCancellations": int(rec.get("totalCancellations", 0)),
                "totalReleased": int(rec.get("totalReleased", 0)),
                "totalCompleted": int(rec.get("totalCompleted", 0)),
                "totalReviews": int(rec.get("totalReviews", 0)),
            }
            for rec in user_records
        ]
        user_list.sort(key=lambda u: u["totalBookings"], reverse=True)
        top_users = user_list[:10]

        if top_users:
            user_keys = [{"userId": u["userId"]} for u in top_users]
            batch_resp = dynamodb.batch_get_item(
                RequestItems={
                    os.environ["USERS_TABLE_NAME"]: {
                        "Keys": user_keys,
                        "ProjectionExpression": "userId, #n",
                        "ExpressionAttributeNames": {"#n": "name"},
                    }
                }
            )
            name_map = {}
            for u in batch_resp.get("Responses", {}).get(os.environ["USERS_TABLE_NAME"], []):
                name_map[u["userId"]] = u.get("name", "Unknown")
            for u in top_users:
                u["userName"] = name_map.get(u["userId"], "Unknown")
                total = u["totalBookings"]
                u["checkInRate"] = round(u["totalCheckIns"] / total, 2) if total > 0 else 0

        spacedate_agg = defaultdict(lambda: {"totalBookings": 0, "totalDays": 0})
        for rec in spacedate_records:
            parts = rec["metricKey"].rsplit("#", 1)
            if len(parts) == 2:
                sid = parts[0]
                spacedate_agg[sid]["totalBookings"] += int(rec.get("totalBookings", 0))
                spacedate_agg[sid]["totalDays"] += 1

        space_utilization = []
        for s in spaces:
            sid = s["spaceId"]
            sd = spacedate_agg.get(sid, {"totalBookings": 0, "totalDays": 0})
            total_days = sd["totalDays"] if sd["totalDays"] > 0 else 1
            total_bookings = sd["totalBookings"]
            utilization = round(total_bookings / (total_days * 20), 3)
            space_utilization.append({
                "spaceId": sid,
                "spaceName": s["spaceName"],
                "spaceType": s.get("spaceType", ""),
                "totalBookings": total_bookings,
                "totalDays": total_days,
                "utilization": utilization,
            })
        space_utilization.sort(key=lambda s: s["utilization"], reverse=True)

        return {
            "statusCode": 200,
            "headers": CORS_HEADERS,
            "body": json.dumps(
                {
                    "global": global_stats,
                    "spaces": spaces,
                    "timeSlots": timeslot_list,
                    "daysOfWeek": dow_list,
                    "heatmap": heatmap_list,
                    "dateTrends": date_list,
                    "userLeaderboard": top_users,
                    "spaceUtilization": space_utilization,
                },
                default=decimal_default,
            ),
        }

    except Exception as e:
        return {
            "statusCode": 500,
            "headers": CORS_HEADERS,
            "body": json.dumps({"error": str(e)}),
        }
