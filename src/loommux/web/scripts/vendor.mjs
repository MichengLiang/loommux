/**
 * 同步、合并并离线核对 vendored.json；合同与理由见 showhouse 的 02 号书 :ref:`副本同步`
 * （bookshelf/books/02-showhouse-design/parts/060-docs-and-sync/020-vendoring.adoc）。
 * sources.path 相对账本所在目录，工具可以和壳一起拷走。
 */
import { execFileSync, spawnSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import * as fs from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, relative, resolve } from 'node:path'
import { parseArgs } from 'node:util'

export function digest(data) {
  return createHash('sha256').update(data).digest('hex')
}

function git(root, ...args) {
  return execFileSync('git', ['-C', root, ...args], {
    timeout: 30_000,
    maxBuffer: 64 * 1024 * 1024,
  })
}

class Source {
  /** commit 是要同步到的提交，null 读工作树；old 是账本上一次钉住的，没有钉过是 null。 */
  constructor(name, root, commit, old) {
    Object.assign(this, { name, root, commit, old })
  }

  read(path, commit = this.commit) {
    return commit == null
      ? fs.readFileSync(resolve(this.root, path))
      : git(this.root, 'show', `${commit}:${path}`)
  }

  listing(directory) {
    if (this.commit == null) {
      const base = resolve(this.root, directory)
      if (!fs.existsSync(base)) return [] // expand 报出来
      return fs
        .readdirSync(base, { recursive: true, withFileTypes: true })
        .filter((entry) => fs.statSync(join(entry.parentPath, entry.name)).isFile())
        .map((entry) =>
          relative(this.root, join(entry.parentPath, entry.name)).split('\\').join('/'),
        )
        .sort()
    }
    // -z 交出原始路径，中文、空格与换行不受 core.quotePath 影响。
    return git(this.root, 'ls-tree', '-r', '-z', '--name-only', this.commit, '--', directory)
      .toString('utf8')
      .split('\0')
      .filter(Boolean)
      .sort()
  }
}

class Report {
  /** @type {string[]} */
  added = []
  /** @type {string[]} */
  updated = []
  /** @type {string[]} */
  removed = []
  /** @type {string[]} */
  merged = []
  /** @type {string[]} */
  conflicts = []
  /** @type {string[]} */
  problems = []
  /** @type {string[]} */
  pins = []

  get ok() {
    return this.conflicts.length === 0 && this.problems.length === 0
  }

  lines() {
    const out = [...this.pins]
    for (const { title, items } of [
      { title: '新增', items: this.added },
      { title: '更新', items: this.updated },
      { title: '删除', items: this.removed },
      { title: '合并', items: this.merged },
      { title: '冲突（文件里留着冲突标记，合完再跑一次）', items: this.conflicts },
      { title: '问题', items: this.problems },
    ]) {
      if (items.length) out.push(`${title}：`, ...items.map((item) => `  ${item}`))
    }
    if (out.length === this.pins.length) out.push('副本与来源一致，没有改动。')
    return out
  }
}

function expand(source, take) {
  const expected = new Map()
  for (const { from: origin, to: target } of take) {
    const pairs = origin.endsWith('/')
      ? source.listing(origin).map((path) => [target + path.slice(origin.length), path])
      : [[target, origin]]
    // 多半是链接还没建、路径写错了；照“来源一份也没有了”办，应用里的副本就全被删掉。真的不要了，去掉 take 里这一条。
    if (pairs.length === 0) {
      throw new Error(
        `${source.name} 的 ${origin} 里一份文件也没有，在 ${source.root} 找的；副本没有动`,
      )
    }
    for (const [local, path] of pairs) {
      if (expected.has(local)) {
        throw new Error(
          `${source.name} 的 take 把 ${expected.get(local)} 与 ${path} 都拷到 ${local}`,
        )
      }
      expected.set(local, path)
    }
  }
  return expected
}

function merge(target, base, theirs, labels) {
  const scratch = fs.mkdtempSync(join(tmpdir(), 'vendor-merge-'))
  try {
    const baseFile = join(scratch, 'base')
    const theirsFile = join(scratch, 'theirs')
    fs.writeFileSync(baseFile, base)
    fs.writeFileSync(theirsFile, theirs)
    const result = spawnSync(
      'git',
      [
        'merge-file',
        '-p',
        '-L',
        '本地',
        '-L',
        labels[0],
        '-L',
        labels[1],
        target,
        baseFile,
        theirsFile,
      ],
      { timeout: 30_000, maxBuffer: 64 * 1024 * 1024 },
    )
    // git 以冲突数（最多 127）作为退出码；255 是执行错误，不能把错误输出当作文件内容。
    if (result.error) throw result.error
    if (result.status == null || result.status > 127) {
      throw new Error(`git merge-file 失败：${result.stderr.toString('utf8')}`)
    }
    fs.writeFileSync(target, result.stdout)
    return result.status > 0
  } finally {
    fs.rmSync(scratch, { recursive: true, force: true })
  }
}

/** 开一个来源：钉住提交的推进到 commit，缺省是它的 HEAD；没有钉住的读工作树。 */
function openSource(web, name, spec, commit) {
  const root = resolve(web, spec.path)
  if (spec.commit == null) return new Source(name, root, null, null)
  const next = git(root, 'rev-parse', '--verify', `${commit ?? 'HEAD'}^{commit}`)
    .toString()
    .trim()
  return new Source(name, root, next, spec.commit)
}

/** 照拷一份，交回它算报告里的哪一栏。与原来一样时不写，是 null：写了，正在跑的门禁与开发服务器会当它变了。 */
function writeCopy(target, data) {
  const isNew = !fs.existsSync(target)
  if (!isNew && fs.readFileSync(target).equals(data)) return null
  fs.mkdirSync(dirname(target), { recursive: true })
  fs.writeFileSync(target, data)
  return isNew ? 'added' : 'updated'
}

/** 有意改过的一份：来源也改了它，才把来源的改动合进来。交回的同 writeCopy。 */
function mergeCopy(source, path, target) {
  const base = source.read(path, source.old)
  const theirs = source.read(path)
  if (base.equals(theirs)) return null
  const labels = [source.old.slice(0, 7), source.commit.slice(0, 7)]
  return merge(target, base, theirs, labels) ? 'conflicts' : 'merged'
}

/** 把一个来源的各份写好，写了什么记进 report；交回照拷的那几份，进账本的 copies。 */
function syncSource(web, source, take, { modified, report }) {
  const expected = expand(source, take)
  const copies = []
  for (const [file, path] of expected) {
    const target = resolve(web, file)
    if (!modified.has(file)) {
      const data = source.read(path)
      const change = writeCopy(target, data)
      if (change) report[change].push(file)
      copies.push({ file, from: `${source.name}/${path}`, sha256: digest(data) })
    } else if (source.old == null) {
      report.problems.push(`${file}：${source.name} 没有钉住提交，有意改过的副本没法三方合并`)
    } else {
      const change = mergeCopy(source, path, target)
      if (change) report[change].push(file)
    }
  }
  for (const [file, entry] of modified) {
    if (!expected.has(file)) {
      report.problems.push(`${file}：来源里没有 ${entry.from} 了，这份有意改过的副本要人决定去留`)
    }
  }
  return copies
}

/** 同步就是认可本地副本此刻的样子；尚未解决的冲突不能获得新的认可哈希。 */
function approve(web, entry, report) {
  const { file } = entry
  const data = fs.readFileSync(resolve(web, file))
  if (data.includes(Buffer.from('<<<<<<< '))) {
    if (!report.conflicts.includes(file)) report.conflicts.push(file)
    return
  }
  entry.sha256 = digest(data)
  if ('contains' in entry && !data.toString('utf8').includes(entry.contains)) {
    report.problems.push(`${file} 少了 ${entry.contains}`)
  }
}

/** 来源不再提供的副本，跟着删。 */
function removeCopies(web, copies, report) {
  for (const { file } of copies) {
    fs.rmSync(resolve(web, file), { force: true })
    report.removed.push(file)
  }
}

/** 按码位排，不看语言：账本在哪台机器上写出来都一样。 */
const byFile = (a, b) => (a.file < b.file ? -1 : a.file > b.file ? 1 : 0)

/** --commit 只说得清一个来源推进到哪里。 */
function assertOnePinned(sources) {
  const pinned = [...sources].filter(([, spec]) => 'commit' in spec).map(([name]) => name)
  if (pinned.length !== 1) {
    throw new Error(
      `--commit 要恰好对应一个钉住提交的来源，这里有 ${pinned.length} 个：${pinned.join(', ')}`,
    )
  }
}

/** 账本里的 from 以来源的名字开头。 */
const sourceOf = (entry) => entry.from.split('/')[0]

/**
 * @param {string} web 账本所在的目录
 * @param {string | null} [commit] 推进到来源的哪个提交，不给就是它的 HEAD
 */
export function sync(web, commit = null) {
  web = resolve(web)
  const ledgerPath = join(web, 'vendored.json')
  const ledger = JSON.parse(fs.readFileSync(ledgerPath, 'utf8'))
  const sources = new Map(Object.entries(ledger.sources).filter(([, spec]) => 'take' in spec))
  if (commit != null) assertOnePinned(sources)
  const report = new Report()
  const allModified = ledger.modified ?? []
  const kept = new Set(allModified.map(({ file }) => file))
  const copies = ledger.copies.filter((copy) => !sources.has(sourceOf(copy)))
  for (const [name, spec] of sources) {
    const source = openSource(web, name, spec, commit)
    const own = allModified.filter((entry) => sourceOf(entry) === name)
    const modified = new Map(own.map((entry) => [entry.file, entry]))
    const fresh = syncSource(web, source, spec.take, { modified, report })
    if (source.old != null) {
      report.pins.push(`${name}：${source.old.slice(0, 7)} → ${source.commit.slice(0, 7)}`)
      spec.commit = source.commit
    }
    copies.push(...fresh)
    for (const { file } of fresh) kept.add(file)
  }
  // 等全部来源都写好再清：一份副本可以改由另一个来源提供。
  const stale = ledger.copies.filter((copy) => sources.has(sourceOf(copy)) && !kept.has(copy.file))
  removeCopies(web, stale, report)
  for (const entry of allModified) if (sources.has(sourceOf(entry))) approve(web, entry, report)
  ledger.copies = copies.toSorted(byFile)
  fs.writeFileSync(ledgerPath, JSON.stringify(ledger, null, 2) + '\n')
  return report
}

export function check(web) {
  const ledger = JSON.parse(fs.readFileSync(resolve(web, 'vendored.json'), 'utf8'))
  const drifted = []
  for (const copy of ledger.copies) {
    const path = resolve(web, copy.file)
    if (!fs.existsSync(path)) {
      drifted.push(`${copy.file} 不在了，账本说它拷自 ${copy.from}`)
    } else if (digest(fs.readFileSync(path)) !== copy.sha256) {
      drifted.push(`${copy.file} 与 ${copy.from} 不再逐字节相同`)
    }
  }
  for (const entry of ledger.modified ?? []) {
    const path = resolve(web, entry.file)
    if (!fs.existsSync(path)) {
      drifted.push(`${entry.file} 不在了，它是有意改过的 ${entry.from}`)
      continue
    }
    const data = fs.readFileSync(path)
    if (digest(data) !== entry.sha256) {
      drifted.push(
        `${entry.file} 又动过：它有意与 ${entry.from} 不同，改完跑一次同步，账本才认可新的样子`,
      )
    }
    if ('contains' in entry && !data.toString('utf8').includes(entry.contains)) {
      drifted.push(`${entry.file} 少了 ${entry.contains}`)
    }
  }
  return drifted
}

function main() {
  const { values, positionals } = parseArgs({
    allowPositionals: true,
    options: { commit: { type: 'string' }, check: { type: 'boolean', default: false } },
  })
  if (positionals.length !== 1 || (values.check && values.commit !== undefined)) {
    throw new Error('用法：node scripts/vendor.mjs <web> [--commit <提交> | --check]')
  }
  const web = resolve(positionals[0])
  if (values.check) {
    const drifted = check(web)
    console.log(drifted.length ? drifted.join('\n') : '副本与 vendored.json 一致。')
    return drifted.length ? 1 : 0
  }
  const report = sync(web, values.commit)
  console.log(report.lines().join('\n'))
  return report.ok ? 0 : 1
}

if (import.meta.main) {
  try {
    process.exitCode = main()
  } catch (error) {
    console.error(error.message)
    process.exitCode = 1
  }
}
