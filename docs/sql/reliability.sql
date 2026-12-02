-- Overheat Guard: reliability-test queries for server/guard.db
-- Schema: server/app.py SCHEMA (readings, request_log, alerts, settings, device_state).
-- All times in the DB are Unix epoch seconds (UTC):
--   readings.ts_epoch    = when the DEVICE took the reading (its NTP clock)
--   readings.received_at = when the SERVER stored it
--   request_log.at, alerts.at = server time
--
-- How to run (read-only, safe while the server is running):
--   cd server
--   sqlite3 -readonly -header -column guard.db
--   .parameter set :dev   "'guard-01'"
--   .parameter set :start "unixepoch('2026-11-20 10:00:00','utc')"   -- run start, LOCAL time
--   .parameter set :end   "unixepoch('2026-11-23 10:00:00','utc')"   -- run end, LOCAL time
--   (needs sqlite3 >= 3.38 for unixepoch(); macOS ships a newer one. 'utc' converts local -> UTC.)
--   .read ../docs/sql/reliability.sql
-- Or: python3 tools/reliability_report.py --start "2026-11-20 10:00" --end "2026-11-23 10:00"
--     (local time; it runs exactly these queries).
-- The firmware sends one live reading every 3 s (SEND_MS) and, while offline, queues one per 10 s
-- (QUEUE_EVERY_MS). seq jumps after a reboot (blocks of 50 reserved in NVS), so never count
-- messages from seq differences.

-- Q1. Run window and uptime as seen by the server
SELECT 'Q1 window' AS q,
       datetime(MIN(ts_epoch),'unixepoch','localtime') AS first_reading,
       datetime(MAX(ts_epoch),'unixepoch','localtime') AS last_reading,
       ROUND((MAX(ts_epoch)-MIN(ts_epoch))/3600.0, 2)   AS span_h,
       ROUND((:end - :start)/3600.0, 2)                 AS planned_h
FROM readings WHERE device_id = :dev AND ts_epoch BETWEEN :start AND :end;

-- Q2. Messages expected vs received
--   expected_live = planned seconds / 3 s;  received = distinct readings stored (live + buffered).
--   coverage_10s = share of 10-second slots holding at least one reading (fair to the offline
--   queue, which keeps one reading per 10 s).
SELECT 'Q2 counts' AS q,
       CAST((:end - :start) / 3 AS INTEGER)                        AS expected_live_3s,
       COUNT(*)                                                    AS received_total,
       SUM(buffered = 0)                                           AS received_live,
       SUM(buffered = 1)                                           AS received_buffered,
       ROUND(100.0 * COUNT(*) / ((:end - :start) / 3), 2)          AS pct_of_expected,
       COUNT(DISTINCT CAST(ts_epoch / 10 AS INTEGER))              AS slots_10s_covered,
       CAST((:end - :start) / 10 AS INTEGER)                       AS slots_10s_total,
       ROUND(100.0 * COUNT(DISTINCT CAST(ts_epoch / 10 AS INTEGER)) / ((:end - :start) / 10), 2) AS coverage_10s_pct
FROM readings WHERE device_id = :dev AND ts_epoch BETWEEN :start AND :end;

-- Q3. Every gap longer than 15 s between consecutive stored readings (device clock),
--     with what happened to seq across it and whether replayed readings exist.
--     (Live readings are 3-4 s apart; queued ones about 12 s apart, so 15 s means data is missing.)
--     After a reboot the first seq is (multiple of 50) + 1, so seq % 50 = 1 with a jump = reboot.
WITH r AS (
  SELECT seq, ts_epoch, buffered,
         LAG(ts_epoch) OVER (ORDER BY ts_epoch) AS prev_ts,
         LAG(seq)      OVER (ORDER BY ts_epoch) AS prev_seq
  FROM readings WHERE device_id = :dev AND ts_epoch BETWEEN :start AND :end)
SELECT 'Q3 gap' AS q,
       datetime(prev_ts,'unixepoch','localtime') AS gap_start,
       datetime(ts_epoch,'unixepoch','localtime') AS gap_end,
       ROUND(ts_epoch - prev_ts) AS gap_s,
       prev_seq, seq, seq - prev_seq AS seq_jump,
       CASE WHEN seq % 50 = 1 AND seq - prev_seq > 1
            THEN 'seq restarted at a new 50-block (reboot likely)' ELSE '' END AS hint,
       buffered AS next_is_buffered
FROM r WHERE prev_ts IS NOT NULL AND ts_epoch - prev_ts > 15
ORDER BY gap_start;

-- Q4. Live-reading gaps that the offline queue later filled (network/server outage + recovery).
--     A long gap here but NOT in Q3 = outage that was fully recovered by replay.
WITH l AS (
  SELECT ts_epoch, LAG(ts_epoch) OVER (ORDER BY ts_epoch) AS prev_ts
  FROM readings WHERE device_id = :dev AND buffered = 0 AND ts_epoch BETWEEN :start AND :end)
SELECT 'Q4 live gap' AS q,
       datetime(prev_ts,'unixepoch','localtime') AS live_gap_start,
       ROUND(ts_epoch - prev_ts) AS live_gap_s,
       (SELECT COUNT(*) FROM readings b WHERE b.device_id = :dev AND b.buffered = 1
          AND b.ts_epoch > l.prev_ts AND b.ts_epoch < l.ts_epoch) AS replayed_in_gap,
       (SELECT ROUND(MAX(b.received_at - b.ts_epoch)) FROM readings b WHERE b.device_id = :dev
          AND b.buffered = 1 AND b.ts_epoch > l.prev_ts AND b.ts_epoch < l.ts_epoch) AS max_replay_delay_s
FROM l WHERE prev_ts IS NOT NULL AND ts_epoch - prev_ts > 30
ORDER BY live_gap_start;

-- Q5. Likely reboots: after a reboot seq resumes at the next reserved block, i.e. seq % 50 = 1 after a jump.
--     (A reboot exactly at a block boundary leaves no jump and is invisible here; use alerts/serial logs.)
WITH r AS (SELECT seq, ts_epoch, LAG(seq) OVER (ORDER BY seq) AS prev_seq
           FROM readings WHERE device_id = :dev AND ts_epoch BETWEEN :start AND :end)
SELECT 'Q5 reboot' AS q, datetime(ts_epoch,'unixepoch','localtime') AS first_after, prev_seq, seq
FROM r WHERE prev_seq IS NOT NULL AND seq - prev_seq > 1 AND seq % 50 = 1
ORDER BY seq;

-- Q6. Every request the server logged in the window, by outcome and reason
SELECT 'Q6 requests' AS q, result, reason, COUNT(*) AS n,
       datetime(MIN(at),'unixepoch','localtime') AS first, datetime(MAX(at),'unixepoch','localtime') AS last
FROM request_log WHERE at BETWEEN :start AND :end
GROUP BY result, reason ORDER BY n DESC;

-- Q7. Server-down suspects: gaps > 60 s in ALL server activity (request_log is append-only).
WITH a AS (SELECT at, LAG(at) OVER (ORDER BY at) AS prev_at FROM request_log WHERE at BETWEEN :start AND :end)
SELECT 'Q7 server quiet' AS q, datetime(prev_at,'unixepoch','localtime') AS quiet_from,
       datetime(at,'unixepoch','localtime') AS quiet_to, ROUND(at - prev_at) AS quiet_s
FROM a WHERE prev_at IS NOT NULL AND at - prev_at > 60 ORDER BY quiet_from;

-- Q8. Alerts in the window (silent -> online pairs = outages the server noticed and pushed)
SELECT 'Q8 alert' AS q, datetime(at,'unixepoch','localtime') AS at_local, kind, message, push_attempted
FROM alerts WHERE device_id = :dev AND at BETWEEN :start AND :end ORDER BY at;

-- Q9. Readings per hour (paste into a chart; low hours point to gaps)
SELECT 'Q9 hourly' AS q, strftime('%Y-%m-%d %H:00', ts_epoch, 'unixepoch', 'localtime') AS hour,
       COUNT(*) AS n, SUM(buffered) AS buffered, ROUND(MIN(temp_c),2) AS min_c, ROUND(MAX(temp_c),2) AS max_c
FROM readings WHERE device_id = :dev AND ts_epoch BETWEEN :start AND :end
GROUP BY hour ORDER BY hour;

-- Q10. Temperature summary and firmware version(s) that ran
SELECT 'Q10 summary' AS q, fw, COUNT(*) AS n, ROUND(MIN(temp_c),2) AS min_c, ROUND(AVG(temp_c),2) AS avg_c,
       ROUND(MAX(temp_c),2) AS max_c, SUM(alert) AS alert_readings
FROM readings WHERE device_id = :dev AND ts_epoch BETWEEN :start AND :end GROUP BY fw;

-- Q11. End-to-end latency of live readings (server receive time minus device timestamp;
--      ts has 1 s resolution and the two clocks differ slightly, so treat this as +/- 1 s)
SELECT 'Q11 latency' AS q, COUNT(*) AS n, ROUND(AVG(received_at - ts_epoch),2) AS avg_s,
       ROUND(MAX(received_at - ts_epoch),2) AS max_s
FROM readings WHERE device_id = :dev AND buffered = 0 AND ts_epoch BETWEEN :start AND :end;
