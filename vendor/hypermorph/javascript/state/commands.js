/**
 * 一条命令的请求与回答：浏览器页面、Node 客户端与渲染组件共用这一份。
 *
 * 命令有两个端点，请求与错误相同，只是交回的不同：``POST /commands`` 只交回业务值
 * ``{value}``——按钮、表单与 Node 的命令方法只要它，这次提交的整份状态不必过线；
 * ``POST /commands/result`` 交回完整提交 ``{object_id, value, snapshot, update}``，给要看这次提交的人。
 *
 * 参数按名字发出（信封的 ``values`` 形式），由服务端照描述排成位置与关键字参数：这条规则只住在服务端，
 * 空位补的是描述里 Python 的默认值。值为 undefined 的键不写进去——那是 JavaScript 表达“省略”的方式，
 * 与请求里没有这个键是同一个意思。名字不在参数表里、空位没有默认值，由服务端以 400（admission）拒绝。
 *
 * 失败有三种，调用方要据此决定下一步：服务端以错误信封
 * 拒绝（``RemoteCommandError``，信封写明是不是执行过、提交过）；回答没有到达（网络
 * 失败、网关的错误页、读不出的响应体），命令可能已经执行，所以是“结果未知”
 * （``CommandResultUnknownError``），这里不自动重试，免得重复提交已经执行的操作；
 * 参数不是 JSON 值，在发出之前就拒绝（``PublicValueError``）。
 *
 * 错误信封（服务端 ``protocol/errors.py`` 的 ``{detail, error}``）只在这里解读：领域给出的
 * 原因在 ``error.message``。各处各读一份时，有一处读错了键，按钮旁就看不到原因。
 */

export class RemoteCommandError extends Error {
  constructor(envelope, response) {
    super(envelope.message);
    this.name = "RemoteCommandError";
    Object.assign(this, envelope);
    this.diagnostics = { status: response.status, url: response.url };
  }
}

export class CommandResultUnknownError extends Error {
  constructor(message, options) {
    super(message, options);
    this.name = "CommandResultUnknownError";
    this.executed = null;
    this.committed = null;
  }
}

export class PublicValueError extends TypeError {
  constructor(message, options) {
    super(message, options);
    this.name = "PublicValueError";
    this.phase = "input";
    this.executed = false;
    this.committed = false;
  }
}

/**
 * 错误响应里服务端写下的 ``error``；不是信封时为 ``null``。
 *
 * 信封是 JSON；网关的错误页是 HTML，解析它会抛错，所以先看 content-type。
 */
export async function errorEnvelope(response) {
  if (!(response.headers?.get("content-type") ?? "").includes("application/json")) return null;
  try {
    return (await response.json())?.error ?? null;
  } catch {
    return null;
  }
}

function encodeCommand(objectId, name, values, caller) {
  const given = Object.fromEntries(Object.entries(values).filter(([, value]) => value !== undefined));
  try {
    // 调用者属于连接或页面，不属于某一条命令：每条命令带着声明的那一个（见 Caller）。
    const declared = caller === null || caller === undefined ? {} : { caller };
    return JSON.stringify({ object_id: objectId, name, values: given, ...declared }, (_key, value) => {
      if (["undefined", "function", "symbol", "bigint"].includes(typeof value)
          || (typeof value === "number" && !Number.isFinite(value))) {
        throw new TypeError("command arguments require JSON values");
      }
      return value;
    });
  } catch (error) {
    throw new PublicValueError("command arguments cannot be encoded", { cause: error });
  }
}

/**
 * 按参数名发出一条命令 ``{objectId, name, values}``，返回业务值 ``{value}``。
 *
 * ``fetch`` 收到的地址是 ``${baseUrl}/commands``；Node 客户端传入自己的 fetch，由它补上
 * 服务地址与关闭信号。中止（AbortError）原样抛出：那是调用方自己的决定，不是结果未知。
 */
export async function postCommand(request, options) {
  return sendCommand("/commands", request, options);
}

/**
 * 与 ``postCommand`` 同一份请求与错误，返回完整提交 ``{object_id, value, snapshot, update}``
 * （``POST /commands/result``）。
 */
export async function postCommandResult(request, options) {
  return sendCommand("/commands/result", request, options);
}

async function sendCommand(
  path,
  { objectId, name, values = {} },
  { baseUrl = "", fetch: send = globalThis.fetch, signal, caller = null } = {},
) {
  const body = encodeCommand(objectId, name, values, caller);
  let response;
  try {
    response = await send(`${baseUrl}${path}`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body,
      ...(signal === undefined ? {} : { signal }),
    });
  } catch (error) {
    if (error?.name === "AbortError") throw error;
    throw new CommandResultUnknownError("command response is unknown", { cause: error });
  }
  if (!response.ok) {
    const envelope = await errorEnvelope(response);
    if (envelope !== null) throw new RemoteCommandError(envelope, response);
    throw new CommandResultUnknownError(`command response is unknown: HTTP ${response.status} without an error envelope`);
  }
  try {
    return await response.json();
  } catch (error) {
    throw new CommandResultUnknownError("command response is unknown", { cause: error });
  }
}

/**
 * 按参数名调用一条命令，交回业务值 ``{value}``：``postCommand({objectId, name, values})`` 的简写。
 */
export async function invokeCommand(objectId, name, values = {}, options = {}) {
  return postCommand({ objectId, name, values }, options);
}
