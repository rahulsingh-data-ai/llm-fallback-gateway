"""Team token buckets and monthly attempt budgets."""
import sqlite3
import time
from datetime import datetime, timezone


class Limit(Exception):
    pass


class LocalLedger:
    def __init__(self, path, clock=time.time):
        self.path, self.clock = path, clock
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS bucket(team TEXT PRIMARY KEY, balance REAL, updated REAL)")
            db.execute("CREATE TABLE IF NOT EXISTS spend(team TEXT, month TEXT, credits INTEGER, PRIMARY KEY(team,month))")

    def take(self, team, rpm):
        with sqlite3.connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            now = self.clock()
            row = db.execute("SELECT balance,updated FROM bucket WHERE team=?", (team,)).fetchone()
            balance = rpm if row is None else min(rpm, row[0] + max(0, now-row[1])*rpm/60)
            if balance < 1:
                raise Limit("rate_limit")
            db.execute("INSERT OR REPLACE INTO bucket VALUES(?,?,?)", (team, balance-1, now))

    def charge(self, team, budget):
        with sqlite3.connect(self.path) as db:
            month = datetime.fromtimestamp(self.clock(), timezone.utc).strftime("%Y-%m")
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT credits FROM spend WHERE team=? AND month=?", (team, month)).fetchone()
            used = row[0] if row else 0
            if used >= budget:
                raise Limit("monthly_budget")
            db.execute("INSERT OR REPLACE INTO spend VALUES(?,?,?)", (team, month, used+1))


class RedisLedger:
    def __init__(self, url):
        import redis
        self.client = redis.Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2)

    def take(self, team, rpm):
        ok = self.client.eval("""
            local t = redis.call('TIME')
            local now = tonumber(t[1]) + tonumber(t[2])/1000000
            local cap = tonumber(ARGV[1])
            local state = redis.call('HMGET',KEYS[1],'balance','updated')
            local balance = cap
            if state[1] then
                balance = math.min(cap, tonumber(state[1]) + math.max(0,now-tonumber(state[2]))*cap/60)
            end
            if balance < 1 then return 0 end
            redis.call('HSET',KEYS[1],'balance',balance-1,'updated',now)
            redis.call('EXPIRE',KEYS[1],120)
            return 1
        """, 1, "gateway:rate:"+team, rpm)
        if not ok:
            raise Limit("rate_limit")

    def charge(self, team, budget):
        month = datetime.now(timezone.utc).strftime("%Y-%m")
        ok = self.client.eval("""
            local used = tonumber(redis.call('GET',KEYS[1]) or 0)
            if used >= tonumber(ARGV[1]) then return 0 end
            redis.call('INCR',KEYS[1])
            redis.call('EXPIRE',KEYS[1], 3456000)
            return 1
        """, 1, f"gateway:spend:{team}:{month}", budget)
        if not ok:
            raise Limit("monthly_budget")
