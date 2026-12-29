# 059 先说什么时候才用 wait 的说明上线以后，照同一个口径再数一次

:发现: 2026-12-22，小汤，与小亮聊 raw/关于等待.txt 时
:代码版本: ``b466c28``，写下时项目里有未提交的改动，行号可能与这个提交对不上
:性质: 改进
:影响: 说明改了管不管用还不知道；没有变少时，Agent 照旧把刚读的一页扣在 wait 后面
:相关: ``loommux#054 等待的数写成了保险``
:复测: ``47f87be`` 上还没到数的时候。日用的守护者 2026-12-23T15:31:48+08:00 起自 ``f67f190``，带着 ``b466c28`` 的新说明：起点写 ``2026-12-23T07:31:48+00:00``，只数那以后开始的会话，2026-12-30 前后够三百多条时再数

## 现象与复现

``wait`` 停住的是读的人：同一条消息里排在它前面、早就跑完的那一页，要等它醒来才读得到。含 ``wait`` 的消息里，把一页这样扣住 20 秒以上的，
2026-12-08 到 15 日中午 339 条里 11 条，15 日中午到 22 日 349 条里 14 条；中间那次改说明（513e0aa）看不出作用。b466c28 把说明改成先说什么时候才用，
考场上方向是对的，样本太小，证明不了。

## 怎样再数

守护者重启、换上 b466c28 以后的代码，过一周左右（攒到三百多条含 ``wait`` 的消息）再数。起点写守护者换上新代码的时刻，只数那以后开始的会话更干净：
早开的会话带着旧的工具说明。下面这段在 2026-12-22 数出的正是上面两组数：

.. code-block:: python

   import json, re
   from datetime import datetime
   from pathlib import Path

   ARCHIVE = Path("/home/t103o/workbench/.claude/transcripts/data/archive")

   def held(since, until):
       """含 wait 的消息有几条；其中几条把一格 5 秒内跑完的页扣住 20 秒以上（不算登记后台的与提交的那几格）。时刻写 UTC 的 ISO。"""
       calls, ends = {}, {}
       for path in ARCHIVE.rglob("*.jsonl"):
           if path.stat().st_mtime < datetime.fromisoformat(since).timestamp():
               continue
           for line in path.open(encoding="utf-8"):
               if '"tool_use' not in line and '"tool_result' not in line:
                   continue
               record = json.loads(line)
               message = record.get("message") or {}
               for block in message.get("content") if isinstance(message.get("content"), list) else []:
                   at = record.get("timestamp", "")
                   if block["type"] == "tool_use" and since <= at < until:
                       calls.setdefault(message["id"], {})[block["id"]] = (at, block["name"].split("__")[-1], block["input"])
                   elif block["type"] == "tool_result" and at:
                       ends.setdefault(block["tool_use_id"], at)
       seconds = lambda a, b: (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()
       waiting, rows = 0, []
       for message in calls.values():
           order = sorted(((at, name, given, ends[id]) for id, (at, name, given) in message.items() if id in ends), key=lambda c: c[0])
           names = [c[1] for c in order]
           if "wait" not in names:
               continue
           waiting += 1
           before = order[: names.index("wait")]
           if not before or any(re.search(r"background=|remind=|service=True|watches\.start", c[2].get("source", "")) for c in before):
               continue
           at, name, given, end = before[-1]
           kept = seconds(end, max(c[3] for c in order))
           if name in ("cell", "look") and seconds(at, end) < 5 and kept >= 20 and not re.search(r'\.commit\(|"git", "commit"', given.get("source", "")):
               rows.append((at, round(kept), given.get("source", "")[:80]))
       return waiting, sorted(rows)
   held("2026-12-15T04:52:00+00:00", "2026-12-22T09:09:30+00:00")   # (349, 14 行)

## 数出来以后

* 比 4%（349 条里 14 条）明显少了：关掉这一份。
* 没有变少：在醒来那一页当场说。设计与认得出的依据在 ``docs/explanation/waiting.rst`` 的“考虑过、因何不取”（“醒来那一页当场说……”那一条）；
  那里的 1.2 秒是照会话记录上的时刻量的，动手前先在守护者那一侧量一遍。

## 修复要守住的

* 登记后台作业、紧接着就等，手上确实没有别的事时是对的，不该被提醒。
* 先看现场再下判断：每条读 ``rows`` 里的源码与前后几句话，有的那一格只定义函数，扣住它没有损失。

## 采纳

:采纳: 2026-12-29，小光与小圈

我们采纳的是同口径复测，暂缓统计，不把原定日期当成期限。样本再积累一段时间以后，只取换上新说明后新开的会话，按上文数含 ``wait`` 的消息，并逐条看现场。守护者记的是请求数，不能当作消息数。

复测要回答说明能不能减少本可先读却被扣住的页。改善明显就到此为止；否则再按 :ref:`等待属于观察者` 的分工，在守护者一侧验证能否认准这种等待，再决定是否当场提醒。此次不加提醒。
