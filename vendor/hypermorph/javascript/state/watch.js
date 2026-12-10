/**
 * 浏览器一端的对象观察：一条 EventSource 承载服务端的一份观察，页面各处以持有表达兴趣。
 *
 * 订阅集合归客户端所有（见 Hypermorph 的“一份观察里的对象会变化”）。每次连接——包括
 * EventSource 的自动重连——都从空组开始，收到 opened 以后声明完整期望状态，
 * 服务端不保存断线之前的组。
 *
 * 同一对象的多个持有者只订阅一次：最后一个持有者释放时对象离开组，全部持有者
 * 暂停时对象才暂停。同一时刻的多次变化合成一次声明；一次声明在途时，后来的
 * 变化等它返回再比较，服务端因此按发出的顺序应用。
 *
 * 这一页只有这一条流，它此刻的声明与连接状态也交给页面：状态栏要说“正在看几个
 * 对象、暂停几个、连着没有”，这些事实在这里，页面不必各自再数一遍持有者。
 *
 * 条目还带着最近应用的那一帧，页面的协议区读它。它只是最近一帧，不是历史：观察者
 * 跟不上时服务端交来一份从手里的版本接到此刻的追赶更新，近期增量接不上才交完整基线
 * （Hypermorph 的“跟不上的读者：近期增量与基线”），与 Python 的 observe_frames 是同一条。
 * 断线时把 frame 清为 null；收到并应用新连接的追赶更新或基线后，才记下新帧。
 *
 * 一帧应用不上（没有基线就来了更新、更新接不上上一版、操作接不上状态）时，只有这个对象进入失败：
 * 失败原因交给订阅者，快照停在最后应用的那一版，之后的更新接不上版本、不再应用，直到
 * 服务端交来新的基线——重连或重新基线，与移除以后再持有等新基线是同一条。异常不抛出
 * 事件监听器：那样它只会成为页面上没人接的错误，这一页的其他对象也看不出发生了什么。
 *
 * 一份载荷读不出（不是 JSON、认不出是哪个对象的）时，这条流上每个还没结束的对象都进入
 * 失败，各自等自己的新基线。读不出就不知道丢的是谁的帧。丢的若是一份更新，下一份接不上
 * 版本，applyFrame 自己会失败；版本号挡不住的有两种：丢的是 closed（它不带版本），条目会
 * 一直是 live；丢的是重连以后的新基线，而断线前留下的快照恰好是同一个版本号，下一份更新照样
 * 接得上，状态却已经和服务端分开——悄悄的偏离比摆出来的失败更糟。失败记在条目上，而不是观察级的失败：那是
 * 声明的失败，下一份被接受的声明就清掉它，而声明补不回丢掉的帧。也不自动重连换基线：
 * 那会盖住协议上的错，错不改就一直循环；失败摆出来，由看的人决定。
 *
 * 同一个身份可以先后属于几个对象，每一项都带着它属于哪一生（Hypermorph 的“同一个身份，先后几生”）。条目记着
 * 最近一份基线的一生。条目已经结束以后，同一身份另一生的帧与结束不写进它：声明在途时，服务端可能已经
 * 把同名的新对象加进了这份观察，而服务端保证旧一生的最终状态与 closed 先到；结束的条目停在最终状态，
 * 接着发出的声明不再含它，服务端随后移除那一生。看的人要看新的一个，释放再持有，从新的基线开始。
 * 条目还开着时到达另一生的基线（断线期间对象关了又开），条目接上新的一生，看的人比 life 就知道换了一个。
 *
 * 声明里要新加入的身份可能此刻没有打开：页面写错了它，服务重启以后代码里不再打开它，或者它要等应用按需打开——
 * 服务端分不出，三种是同一个事实（Hypermorph 的“声明里有的身份没有打开”）。声明照样生效，回答列出这几个身份，条目停在
 * absent，持有它的面板据此说出来；别的条目不受连累。服务端的裁决不原样重问：这份观察里不再声明它，释放再持有、
 * 或新的 opened（可能已是新的 Runtime）时才再问；回答在途时被重新持有的条目不标 absent，下一份声明替它再问。
 *
 * 目录也可以经这条流持有（Hypermorph 的“目录在同一份观察里”）：有持有者时声明带 directory，服务端把目录的
 * 变化以 directory 事件与各对象的帧排在同一条流里。目录只留最新的一份，直到服务端确认移出目录或断线；
 * 没有持有者时不交给页面。同一轮放下又持有时，服务端没有移出目录，不会重发，新的持有者接着读留着的那一份。
 *
 * 声明失败分两类。服务端给出错误信封（JSON 的 ``{error}``）是它对这份声明的裁决：
 * 同一份不再重发，下一次变化发出新的完整声明。网络失败或无法读到裁决时，不知道服务端是否
 * 已经执行了声明；不能再拿旧的声明判断服务端的组。此时按退避重试，到点发出最新的完整声明，
 * 避免服务端或网关出错时立刻反复发出 PUT。
 *
 * 流本身也一样。网络错误时浏览器自己重连；响应不是 200 的事件流时（服务重启的那几百毫秒里，挡在中间的
 * 代理回 502），原生 EventSource 永久放弃这条连接，onerror 里也拿不到状态码。它同样没有到达服务端，所以
 * 不是自己关掉的关闭，这里按同一个退避新建一条（Hypermorph 的“页面跨过一次重启”）。收到 ended 以后不再
 * 重连：那个 Runtime 结束了，跟着服务换到下一个 Runtime 是页面那一层组合的事（WatchProvider），它连
 * 描述一起换。ended 以后才回来的声明撞上的是正在关闭的服务，它的失败不再记下。
 *
 * 断线重连以后，条目手里还有上一条连接最后应用的快照与一生。新的观察照样从空组开始，声明里为这些条目带上
 * since（哪个 Runtime 的第几生、第几版），服务端近期增量接得上就交一份接到此刻的追赶更新，不再交整份基线
 * （Hypermorph 的“暂停恢复与断线重连”）。资格只在 opened 时给到快照健康的条目。条目失败、结束、不在，或本连接
 * 发出不含它的声明时即放弃资格，不等回执：请求可能已生效，removed 可能还在路上，它会清掉状态并使随后到达的追赶更新
 * 接不上。成功加入后也不再带游标，因为它已经在服务端组里。since 不进与 sent 比较的声明文本，否则每来一帧都会重发声明。
 */
import { errorEnvelope } from "./commands.js";
import { RETRY_FIRST, nextRetryDelay } from "./retry.js";
import { applyFrame, decodeObjectEvent, sameLife } from "./index.js";

const UNWATCHED = Object.freeze({ snapshot: null, status: "unwatched", frame: null, failure: null, life: null });
const EMPTY = JSON.stringify({ objects: [], paused: [] });
const EMPTY_DECLARATION = Object.freeze({ objects: Object.freeze([]), paused: Object.freeze([]), directory: false });

export function openObjectWatch({
  baseUrl = "",
  EventSource: Source = globalThis.EventSource,
  fetch: send = globalThis.fetch,
} = {}) {
  // objectId -> 持有者集合；Map 保持插入顺序，声明按页面开始持有的顺序加入对象。
  const holders = new Map();
  // objectId -> 本次连接里的观察进度；views 缓存交出去的不可变条目。
  // 进度的寿命跟着服务端的组，而不是本地的持有者：最后一个持有者释放以后，对象要等
  // 不含它的声明被服务端接受才真正离开组。在那之前又被持有（同一次 React 提交里先卸载
  // 旧屏幕、再挂载新屏幕，就是这样），服务端从没移除它，也就不会再发基线——进度必须留着
  // 接着用。见 prune。
  const progress = new Map();
  const views = new Map();
  const listeners = new Set();
  let directoryHolders = 0;
  let directory = null;
  // sent 也记被拒的请求，不能拿它判断目录是否在组里；没得到裁决时是 null。
  let directoryIncluded = false;
  let identity = null;
  let sent = EMPTY;
  let groupGeneration = 0;
  let sending = false;
  let scheduled = false;
  let finished = false;
  let failure = null;
  let retryTimer = null;
  let retryDelay = RETRY_FIRST;
  // 交出去的声明在内容不变时保持同一个对象，useSyncExternalStore 据此判断不必重绘。
  let declared = EMPTY_DECLARATION;
  let declaredText = EMPTY;

  let source = null;
  // 浏览器放弃了的连接由这里重建（见 connect）：等着的那一次与它的间隔。
  let reconnectTimer = null;
  let reconnectDelay = RETRY_FIRST;

  function notify() {
    for (const listener of listeners) listener();
  }

  function refresh(objectId) {
    const holds = holders.get(objectId);
    // 没有持有者的进度只为可能的再次持有而保留，不交给页面。
    if (holds === undefined) {
      views.delete(objectId);
      return;
    }
    const state = progress.get(objectId);
    const paused = [...holds].every((holder) => holder.paused);
    const status = state.closed
      ? "closed"
      : state.absent
        ? "absent"
        : state.failure !== null
        ? "failed"
        : paused
          ? "paused"
          : state.live
            ? "live"
            : "connecting";
    views.set(objectId, Object.freeze({ snapshot: state.snapshot, status, frame: state.frame, failure: state.failure, life: state.life }));
  }

  // 服务端的组此刻是 group：不在组里、也没有持有者的进度不会再收到帧，丢掉。
  function prune(group) {
    for (const objectId of progress.keys()) {
      if (!holders.has(objectId) && !group.includes(objectId)) progress.delete(objectId);
    }
  }


  // 服务端接受了 body，回答里列出其中没有打开的身份：它们没有进组，条目停在 absent，不再声明；
  // 交回服务端此刻的组，下一次与它比较——不然只为去掉这几个身份就要再发一份。
  function accept(body, absent) {
    const declared = JSON.parse(body);
    const missing = new Set(absent);
    // 这份声明里的条目已经进了服务端的组：此后服务端交过的就是它手里的，不再带 since（见模块说明）。
    for (const objectId of declared.objects) {
      const state = progress.get(objectId);
      if (state !== undefined) state.resume = false;
    }
    for (const objectId of missing) {
      const state = progress.get(objectId);
      // 重新持有的条目要的是此刻的回答：服务端的组里没有它，交回的组也不写它，下一份声明就会再问。
      if (state === undefined || state.closed || state.reheld) continue;
      state.absent = true;
      refresh(objectId);
    }
    const objects = declared.objects.filter((objectId) => !missing.has(objectId));
    const paused = declared.paused.filter((objectId) => !missing.has(objectId));
    prune(objects);
    return JSON.stringify(declared.directory ? { objects, paused, directory: true } : { objects, paused });
  }

  function declarationText() {
    const objects = [];
    const paused = [];
    for (const [objectId, holds] of holders) {
      // 已经关闭的对象不在服务端的组里，没有打开的身份也不在：这份观察已经为它得到回答，再声明只会得到同一个回答（见 accept）。
      const state = progress.get(objectId);
      if (state.closed || state.absent) continue;
      objects.push(objectId);
      if ([...holds].every((holder) => holder.paused)) paused.push(objectId);
    }
    // 没人持有目录时不写这一项：服务端缺省就是不看，不看目录的页面发出的声明与从前一样。
    return JSON.stringify(directoryHolders > 0 ? { objects, paused, directory: true } : { objects, paused });
  }

  function prepareDeclaration(body) {
    const declared = JSON.parse(body);
    const objects = new Set(declared.objects);
    const since = Object.create(null);
    for (const [objectId, state] of progress) {
      // 回答只说发出这一份时就持有着的条目；之后重新持有的等下一份回答。
      state.reheld = false;
      if (!objects.has(objectId)) {
        // 移除一旦发出就可能生效，不能等回执才放弃旧游标。
        state.resume = false;
      } else if (state.resume) {
        since[objectId] = { runtime: state.life.runtime, order: state.life.order, version: state.snapshot.version };
      }
    }
    return Object.keys(since).length === 0 ? body : JSON.stringify({ ...declared, since });
  }

  function schedule() {
    if (scheduled) return;
    scheduled = true;
    queueMicrotask(() => {
      scheduled = false;
      flush();
    });
  }

  async function flush() {
    // 等待重试期间的变化不单独发出：到点时发出的就是最新的完整声明。
    if (identity === null || sending || finished || retryTimer !== null) return;
    const body = declarationText();
    if (body === sent) return;
    const target = identity;
    const generation = groupGeneration;
    const includesDirectory = directoryHolders > 0;
    sending = true;
    let outcome;
    try {
      outcome = await declare(target, prepareDeclaration(body));
    } finally {
      sending = false;
    }
    // ended 以后才回来的声明撞上的是正在关闭的服务：观察已经结束，它的失败说的不是这条流。
    if (finished) return;
    if (outcome.transient !== undefined) {
      if (identity === target) directoryIncluded = null;
      setFailure(outcome.transient);
      // 身份已经换了：新的 opened 重新声明，旧身份上的失败不必再试。
      if (identity === target) {
        // 无回执的声明可能已生效，哪怕又回到上次确认的期望状态也要发出，才能撤销在途的变更。
        sent = null;
        retry();
        return;
      }
    } else if (outcome.error?.identifier?.endsWith("WatchNotFoundError")) {
      retryDelay = RETRY_FIRST;
      // 流已经结束：等重连带来新的 opened，再从空组声明。
      if (identity === target) {
        identity = null;
        notify();
      }
    } else {
      retryDelay = RETRY_FIRST;
      if (identity === target) {
        if (outcome.error === null) {
          // 对象的 closed 会使组的回执过时，但不会改变服务端对这次目录开关的裁决。
          directoryIncluded = includesDirectory;
          if (!includesDirectory) directory = null;
          if (groupGeneration === generation) sent = accept(body, outcome.absent);
          notify();
        } else if (groupGeneration === generation) {
          // 被拒的声明也记为已发出：不重复发送同一份，下一次变化发出新的完整声明。
          sent = body;
        }
      }
      setFailure(outcome.error === null ? null : { status: outcome.status, error: outcome.error });
    }
    flush();
  }

  // 发出一份声明，归成三种结果：接受（error 为 null）、服务端拒绝（error 是信封里的
  // error）、结果未知（transient 是交给 failure 的记录）。
  async function declare(target, body) {
    let response;
    try {
      response = await send(`${baseUrl}/objects/watch/${encodeURIComponent(target)}`, {
        method: "PUT",
        headers: { "content-type": "application/json" },
        body,
      });
      if (response.ok) {
        const absent = (await response.json())?.absent;
        if (!Array.isArray(absent) || !absent.every((objectId) => typeof objectId === "string")) {
          throw new TypeError("watch declaration response must contain an absent array of strings");
        }
        return { status: response.status, error: null, absent };
      }
    } catch (error) {
      return { transient: { status: 0, error: String(error) } };
    }
    const error = await errorEnvelope(response);
    if (error === null) {
      return { transient: { status: response.status, error: `HTTP ${response.status} without an error envelope` } };
    }
    return { status: response.status, error };
  }

  function retry() {
    retryTimer = setTimeout(() => {
      retryTimer = null;
      flush();
    }, retryDelay);
    retryDelay = nextRetryDelay(retryDelay);
  }

  function cancelRetry() {
    if (retryTimer !== null) clearTimeout(retryTimer);
    retryTimer = null;
    retryDelay = RETRY_FIRST;
  }

  function setFailure(next) {
    if (failure === null && next === null) return;
    failure = next;
    notify();
  }

  function onObjectEvent(event) {
    let decoded;
    try {
      decoded = decodeObjectEvent(event.type, event.data);
    } catch (error) {
      // 读不出就不知道丢的是谁的帧：每个还没结束的对象都失败，理由见模块说明。
      const reason = `unreadable ${event.type} event: ${error}`;
      for (const [objectId, state] of progress) {
        if (state.closed) continue;
        state.failure = reason;
        state.resume = false;
        refresh(objectId);
      }
      notify();
      return;
    }
    const state = progress.get(decoded.objectId);
    // 释放之后仍在途中的帧没有读者。
    if (state === undefined) return;
    // 结束的条目停在它那一生的最终状态：另一生的帧与结束是在途声明带进来的新对象，不属于它（见模块说明）。
    // 还没有基线的条目（state.life 为 null）照常接收：它要的就是此刻开着的那一个。
    const other = state.life !== null && !sameLife(state.life, decoded.life);
    if (state.closed && other) return;
    if ("frame" in decoded) {
      // 失败以后只有新的基线接得上；更新不改变任何东西，也不必通知。
      if (state.failure !== null && decoded.frame.kind !== "snapshot") return;
      try {
        // 续接只能用同一生的快照；换了一生必须用基线。
        if (other && decoded.frame.kind !== "snapshot") throw new Error("an update of another life of the same identity");
        state.snapshot = applyFrame(state.snapshot, decoded.frame);
      } catch (error) {
        state.failure = String(error);
        state.resume = false;
        refresh(decoded.objectId);
        notify();
        return;
      }
      if (decoded.frame.kind === "snapshot") state.life = decoded.life;
      state.frame = decoded.frame;
      state.failure = null;
      state.live = true;
    } else if (other) {
      // 条目已经接上了更晚的一生，旧一生迟到的结束不改变它。
      return;
    } else if (decoded.end === "closed") {
      state.closed = true;
      state.resume = false;
      // 关闭以后服务端的组不再等于上一份声明：服务端自己移出了它，一份在途的声明又可能把同名的新对象加了
      // 进去。sent 记的是服务端的组，此刻说不准，所以下一份声明总要发出：不含它的声明移除可能加进来的
      // 新对象；释放结束的条目、同一轮又持有同一身份（看的人换一块新面板接新的一生）时，含它的声明让服务端
      // 加入新的那一个——若照旧与 sent 比较，这份声明与上一份逐字相同，不会发出。
      groupGeneration += 1;
      sent = null;
      schedule();
    } else {
      // 移除以后又被持有：服务端的下一帧是新的基线。
      state.resume = false;
      state.snapshot = null;
      state.frame = null;
      state.failure = null;
      state.live = false;
      state.life = null;
    }
    refresh(decoded.objectId);
    notify();
  }

  function onDirectory(event) {
    // PUT 回执与流没有共同的到达顺序：在途或结果未知时，来的可能是唯一的一份基线。
    if (identity === null || (!sending && directoryIncluded === false)) return;
    try {
      directory = Object.freeze(JSON.parse(event.data).map((descriptor) => Object.freeze(descriptor)));
    } catch {
      // 读不出的目录不写进去：下一份到达时就是最新的，目录本来就只留最新的一份。
      return;
    }
    notify();
  }

  function connect() {
    source = new Source(`${baseUrl}/objects/watch`);
    source.addEventListener("opened", (event) => {
      identity = JSON.parse(event.data).watch;
      reconnectDelay = RETRY_FIRST;
      // 新的观察从空组开始，与空声明相同；还没有持有任何对象时不必发出声明。
      sent = EMPTY;
      directoryIncluded = false;
      directory = null;
      // 等着的重试属于上一个身份。
      cancelRetry();
      prune([]);
      for (const [objectId, state] of progress) {
        // 上一条连接留下的健康快照，在新的组里从它接上（见模块说明）。
        state.resume = state.snapshot !== null && state.failure === null && !state.closed && !state.absent;
        // 回答属于上一份观察：新的一份（服务被硬杀以后，可能已是新的 Runtime）再问一次。
        if (!state.absent) continue;
        state.absent = false;
        refresh(objectId);
      }
      schedule();
      notify();
    });
    for (const name of ["snapshot", "update", "closed", "removed"]) {
      source.addEventListener(name, onObjectEvent);
    }
    source.addEventListener("directory", onDirectory);
    source.addEventListener("ended", () => {
      finished = true;
      cancelRetry();
      source.close();
      for (const [objectId, state] of progress) {
        state.closed = true;
        state.resume = false;
        refresh(objectId);
      }
      notify();
    });
    source.onerror = () => {
      // 页面关掉或收到 ended 以后的错误不是断线。
      if (finished) return;
      // 浏览器放弃了这条连接（响应不是 200 的事件流，例如网关在服务不在时回的 502）：它不再自己重连，
      // 由这里按退避重建；网络错误时 readyState 是 CONNECTING，浏览器自己重连。
      if (source.readyState === Source.CLOSED) {
        reconnectTimer = setTimeout(() => {
          reconnectTimer = null;
          connect();
        }, reconnectDelay);
        reconnectDelay = nextRetryDelay(reconnectDelay);
      }
      identity = null;
      directory = null;
      cancelRetry();
      for (const [objectId, state] of progress) {
        state.live = false;
        state.frame = null;
        refresh(objectId);
      }
      notify();
    };
  }
  connect();

  function hold(objectId, { paused = false } = {}) {
    const holder = { paused };
    if (!holders.has(objectId)) {
      holders.set(objectId, new Set());
      if (!progress.has(objectId)) {
        progress.set(objectId, { snapshot: null, live: false, closed: finished, absent: false, reheld: false, resume: false, frame: null, failure: null, life: null });
      } else {
        progress.get(objectId).reheld = true;
      }
    }
    holders.get(objectId).add(holder);
    let released = false;
    const change = () => {
      if (released) return;
      refresh(objectId);
      schedule();
      notify();
    };
    change();
    return {
      objectId,
      pause() {
        holder.paused = true;
        change();
      },
      resume() {
        holder.paused = false;
        change();
      },
      release() {
        if (released) return;
        released = true;
        const holds = holders.get(objectId);
        holds.delete(holder);
        if (holds.size === 0) {
          holders.delete(objectId);
          // 已经关闭的对象不在服务端的组里，不会再有帧，也不会出现在任何声明里——prune 等不到
          // 不含它的声明，进度只能在这里丢掉。同一个身份之后可能重新打开（Runtime 允许关闭后
          // 以同一身份再 open）；再持有时它像第一次持有那样被声明，而不是停在旧对象的结束上。
          if (!finished && (progress.get(objectId)?.closed || progress.get(objectId)?.absent)) progress.delete(objectId);
        }
        refresh(objectId);
        schedule();
        notify();
      },
    };
  }

  return {
    hold,
    holdDirectory() {
      directoryHolders += 1;
      let released = false;
      schedule();
      notify();
      return {
        release() {
          if (released) return;
          released = true;
          directoryHolders -= 1;
          schedule();
          notify();
        },
      };
    },
    read: (objectId) => views.get(objectId) ?? UNWATCHED,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    close() {
      finished = true;
      if (reconnectTimer !== null) clearTimeout(reconnectTimer);
      cancelRetry();
      source.close();
      listeners.clear();
    },
    get failure() {
      return failure;
    },
    get directory() {
      return directoryHolders > 0 ? directory : null;
    },
    get declaration() {
      const text = declarationText();
      if (text !== declaredText) {
        const { objects, paused, directory: watching = false } = JSON.parse(text);
        declared = Object.freeze({ objects: Object.freeze(objects), paused: Object.freeze(paused), directory: watching });
        declaredText = text;
      }
      return declared;
    },
    get connection() {
      if (finished) return "ended";
      return identity === null ? "connecting" : "open";
    },
  };
}
