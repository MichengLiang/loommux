/**
 * 页面里对象的描述：按身份取一次，只记住成功的那份，随持有者的生死淘汰。
 *
 * 描述在对象打开期间不变，同一页的几张卡片看同一个对象时只请求一次。它的寿命跟着
 * 持有者，与 ``openObjectWatch`` 的持有一一对应：最后一个持有者释放时丢掉。这样身份
 * 不断增长的页面（列车、运行编号）不会只增不减；同一身份关闭后又以新对象打开时，
 * 新的持有会重新请求，而不是拿旧对象的描述去解析新对象的快照。对象关闭了却仍被持有时
 * 不丢：卡片还要用它画对象最后的样子；观察那边也要等持有者全部释放，才会重新声明这个
 * 身份（见 watch.js 的 release），所以“关闭后再打开”总是先经过最后一次释放。
 *
 * 丢在最后一次释放的那一拍过完以后：同一次 React 提交里先卸载旧件、再挂载新件（换屏、面板换代）时，
 * 新的持有接着用手里的描述，不再请求一次，页面不闪“正在连接”。这与观察那边是同一条规矩：同一拍里释放又持有，
 * 服务端从没移除它（watch.js 的 progress）。那一拍里同一身份若换成了新对象（面板换代就是这样），留着的是旧一生的
 * 描述，新的持有者按条目的一生读，对不上就读到没有描述、``retry`` 重新取（见下一段）。
 *
 * 只有一处例外：服务被硬杀以后同一份观察自己重连，还开着的条目接上新 Runtime 里的新一生，持有一直没有释放。
 * 描述属于一生（它带着 ``life``\ ），旧一生的那一份既缺新加的字段，也不该拿去解读新一生的快照。所以读与重取都
 * 可以带上条目此刻的一生：描述的一生与它不同，读到的是没有描述，``retry`` 重新取这个身份此刻的描述（见 Hypermorph
 * 的“页面跨过一次重启”）。取回来的若又是更晚的一生（其间又重启了一次），等条目跟上再比。条目还没有一生、或描述
 * 没写一生时无从比较，照旧交出。
 *
 * 失败不记住，按 watch.js 的两类分开处理。服务端以错误信封给出的裁决（对象还没打开的
 * 404 等）是它此刻的回答，原样再问只会得到同一个回答：记下失败，由调用方在情况变了时
 * ``retry``——例如对象在观察里变成 live：先看、后打开的页面第一次得到 404，对象出生以后
 * 再取就拿到了。没有到达服务端的暂时故障（网络失败、不是信封的错误响应）没有新事件会
 * 提醒调用方，所以仍被持有期间按退避自己重取（retry.js），释放时取消。
 */
import { errorEnvelope } from "./commands.js";
import { sameLife } from "./index.js";
import { RETRY_FIRST, nextRetryDelay } from "./retry.js";

const UNDESCRIBED = Object.freeze({ descriptor: null, failure: null });

/** 这一份描述是不是条目此刻那一生的；无从比较时算是。 */
function belongs(view, life) {
  const own = view.descriptor?.life ?? null;
  return life === null || own === null || sameLife(own, life);
}

export function openDescriptorCache({ baseUrl = "", fetch: send = globalThis.fetch } = {}) {
  // objectId -> { holders, request, timer, delay, view }；request 是在途的那一次请求，timer 是等着的
  // 退避重取，view 是交出去的不可变条目。
  const entries = new Map();
  const listeners = new Set();

  function notify() {
    for (const listener of listeners) listener();
  }

  async function request(objectId, entry) {
    let view;
    let transient = false;
    try {
      const response = await send(`${baseUrl}/object/descriptor?${new URLSearchParams({ object_id: objectId })}`);
      if (response.ok) {
        view = Object.freeze({ descriptor: await response.json(), failure: null });
      } else {
        const error = await errorEnvelope(response);
        transient = error === null;
        view = Object.freeze({ descriptor: null, failure: { status: response.status, error: error ?? `HTTP ${response.status}` } });
      }
    } catch (error) {
      transient = true;
      view = Object.freeze({ descriptor: null, failure: { status: 0, error: String(error) } });
    }
    // 请求在途时持有者全部释放、又重新持有，换了一个新条目：旧请求的结果不属于它。
    if (entries.get(objectId) !== entry) return;
    entry.request = null;
    entry.view = view;
    if (transient) {
      entry.timer = setTimeout(() => {
        entry.timer = null;
        start(objectId, entry);
      }, entry.delay);
      entry.delay = nextRetryDelay(entry.delay);
    } else {
      entry.delay = RETRY_FIRST;
    }
    notify();
  }

  function start(objectId, entry) {
    entry.request = request(objectId, entry);
  }

  // 最后一个持有者释放以后，等这一拍过完再丢；其间又被持有就留着（见文件开头）。
  function evictLater(objectId, entry) {
    queueMicrotask(() => {
      if (entry.holders !== 0 || entries.get(objectId) !== entry) return;
      if (entry.timer !== null) clearTimeout(entry.timer);
      entries.delete(objectId);
      notify();
    });
  }

  return {
    /** 持有一个身份的描述：第一次持有时请求；返回的 release 只生效一次。 */
    hold(objectId) {
      let entry = entries.get(objectId);
      if (entry === undefined) {
        entry = { holders: 0, request: null, timer: null, delay: RETRY_FIRST, view: UNDESCRIBED };
        entries.set(objectId, entry);
        start(objectId, entry);
      }
      entry.holders += 1;
      let released = false;
      return {
        release() {
          if (released) return;
          released = true;
          entry.holders -= 1;
          if (entry.holders === 0) evictLater(objectId, entry);
        },
      };
    },
    /** 被持有、没有请求在途、也没有在等退避重取，而手里没有描述或描述不是 ``life`` 那一生时再取一次；其余情况什么都不做。 */
    retry(objectId, life = null) {
      const entry = entries.get(objectId);
      if (entry === undefined || entry.request !== null || entry.timer !== null) return;
      if (entry.view.descriptor !== null && belongs(entry.view, life)) return;
      start(objectId, entry);
    },
    /** 此刻的条目 ``{descriptor, failure}``；内容不变时是同一个对象。没有持有、或描述不是 ``life`` 那一生时两者都是 null。 */
    read(objectId, life = null) {
      const view = entries.get(objectId)?.view ?? UNDESCRIBED;
      return belongs(view, life) ? view : UNDESCRIBED;
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}
