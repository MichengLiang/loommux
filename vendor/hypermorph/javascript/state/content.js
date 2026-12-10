/**
 * 字节的路，浏览器这一侧：先把文件送上 ``POST /content`` 拿回 ``Content``，再把它当作普通的参数交给命令；
 * 取回时照值拼出 ``GET /content/{sha256}?type=…``（设计见 persistence 的“二进制的值”）。
 *
 * 上传用 ``XMLHttpRequest``：``fetch`` 拿不到上传进度。同样的字节交回同一个 ``Content``，回答没有到达时
 * （``CommandResultUnknownError``）可以放心重传，这里不自动重传，由调用方决定。
 */

import { CommandResultUnknownError, RemoteCommandError } from "./commands.js";

/** 一份内容的地址：类型照值里的 ``media_type`` 写进 ``?type=``，值是类型唯一的出处。 */
export function contentUrl(content, { baseUrl = "" } = {}) {
  return `${baseUrl}/content/${content.sha256}?type=${encodeURIComponent(content.media_type)}`;
}

/**
 * 把一个 ``File`` 或 ``Blob`` 送进服务的内容仓，交回 ``Content``。
 *
 * 类型取 ``file.type``，浏览器认不出时是 ``application/octet-stream``。``onProgress({loaded, total})`` 随上传推进被调用；
 * ``signal`` 中止时以 ``AbortError`` 拒绝，那是调用方自己的决定，不是结果未知。服务端以错误信封拒绝（例如类型不是
 * ``type/subtype``）是 ``RemoteCommandError``。
 */
export function uploadContent(file, { baseUrl = "", onProgress, signal, XMLHttpRequest: Request = globalThis.XMLHttpRequest } = {}) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException("upload aborted", "AbortError"));
      return;
    }
    const request = new Request();
    const url = `${baseUrl}/content`;
    request.open("POST", url);
    request.setRequestHeader("content-type", file.type || "application/octet-stream");
    if (onProgress) request.upload.onprogress = (event) => onProgress({ loaded: event.loaded, total: event.total });
    const abort = () => request.abort();
    signal?.addEventListener("abort", abort, { once: true });
    const settle = (outcome) => {
      signal?.removeEventListener("abort", abort);
      outcome();
    };
    request.onload = () => settle(() => {
      const answer = parse(request.responseText);
      if (request.status >= 200 && request.status < 300 && answer !== null) resolve(answer);
      else if (answer?.error) reject(new RemoteCommandError(answer.error, { status: request.status, url }));
      else reject(new CommandResultUnknownError(`upload response is unknown: HTTP ${request.status} without an error envelope`));
    });
    request.onerror = () => settle(() => reject(new CommandResultUnknownError("upload response is unknown")));
    request.onabort = () => settle(() => reject(new DOMException("upload aborted", "AbortError")));
    request.send(file);
  });
}

function parse(text) {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}
