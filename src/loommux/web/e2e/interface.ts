/*
 * 守护者的接口有哪些地址：对象协议的那几条（Hypermorph 给出），与守护者自己的一条（交回那一页，docs/explanation/doors.rst 的
 * “Agent 那扇门与自己的页面”）。对着假守护者的与接真守护者的两层共用。
 */
import type { ConsoleMessage } from '@playwright/test'

import { isProtocolUrl } from '../hypermorph/world/route.js'

/** 守护者自己的路由：GET /kernels/{id}/cells/{n}/page。 */
export const isKeeperRoute = (url: URL) => /^\/kernels\/[^/]+\/cells\/\d+\/page$/.test(url.pathname)

/**
 * 接口回答 4xx、用例掐断请求、守护者不在的时候，浏览器自己往控制台写一行“Failed to load resource”，来源是接口的地址；页面已经接住
 * 并画了出来，不是程序错误。
 */
export const isInterfaceFailure = (message: ConsoleMessage) => {
  const { url } = message.location()
  return URL.canParse(url) && (isProtocolUrl(url) || isKeeperRoute(new URL(url)))
}
