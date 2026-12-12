/**
 * 同步、合并并离线核对 vendored.json；合同与理由见 showhouse 的 02 号书《副本同步》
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
  constructor(name, root, commit) {
    Object.assign(this, { name, root, commit })
  }

  read(path, commit = this.commit) {
    return commit == null
      ? fs.readFileSync(resolve(this.root, path))
      : git(this.root, 'show', `${commit}:${path}`)
  }

  listing(directory) {
    if (this.commit == null) {
      const base = resolve(this.root, directory)
      if (!fs.existsSync(base)) return []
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
  added = []
  updated = []
  removed = []
  merged = []
  conflicts = []
  problems = []
  pins = []

  get ok() {
    return this.conflicts.length === 0 && this.problems.length === 0
  }

  lines() {
    const out = [...this.pins]
    for (const [title, items] of [
      ['新增', this.added],
      ['更新', this.updated],
      ['删除', this.removed],
      ['合并', this.merged],
      ['冲突（文件里留着冲突标记，合完再跑一次）', this.conflicts],
      ['问题', this.problems],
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

function syncSource(web, name, spec, commit, modified, report) {
  const root = resolve(web, spec.path)
  const old = spec.commit
  let next = null
  if (old != null) {
    next = git(root, 'rev-parse', '--verify', `${commit ?? 'HEAD'}^{commit}`)
      .toString()
      .trim()
    report.pins.push(`${name}：${old.slice(0, 7)} → ${next.slice(0, 7)}`)
  }
  const source = new Source(name, root, next)
  const expected = expand(source, spec.take)
  const mine = new Map([...modified].filter(([, entry]) => entry.from.startsWith(`${name}/`)))
  const copies = []
  for (const [file, path] of expected) {
    const target = resolve(web, file)
    if (mine.has(file)) {
      if (old == null || next == null) {
        report.problems.push(`${file}：${name} 没有钉住提交，有意改过的副本没法三方合并`)
        continue
      }
      const base = source.read(path, old)
      const theirs = source.read(path, next)
      if (!base.equals(theirs)) {
        const conflicted = merge(target, base, theirs, [old.slice(0, 7), next.slice(0, 7)])
        ;(conflicted ? report.conflicts : report.merged).push(file)
      }
      continue
    }
    const data = source.read(path)
    if (!fs.existsSync(target)) report.added.push(file)
    else if (!fs.readFileSync(target).equals(data)) report.updated.push(file)
    fs.mkdirSync(dirname(target), { recursive: true })
    fs.writeFileSync(target, data)
    copies.push({ file, from: `${name}/${path}`, sha256: digest(data) })
  }
  for (const [file, entry] of mine) {
    if (!expected.has(file)) {
      report.problems.push(`${file}：来源里没有 ${entry.from} 了，这份有意改过的副本要人决定去留`)
    }
  }
  if (next != null) spec.commit = next
  return copies
}

export function sync(web, commit = null) {
  web = resolve(web)
  const ledgerPath = join(web, 'vendored.json')
  const ledger = JSON.parse(fs.readFileSync(ledgerPath, 'utf8'))
  const sources = new Map(Object.entries(ledger.sources).filter(([, spec]) => 'take' in spec))
  const pinned = [...sources].filter(([, spec]) => 'commit' in spec).map(([name]) => name)
  if (commit != null && pinned.length !== 1) {
    throw new Error(
      `--commit 要恰好对应一个钉住提交的来源，这里有 ${pinned.length} 个：${pinned.join(', ')}`,
    )
  }
  const report = new Report()
  const modified = new Map((ledger.modified ?? []).map((entry) => [entry.file, entry]))
  const previous = new Map(ledger.copies.map((copy) => [copy.file, copy]))
  const copies = ledger.copies.filter((copy) => !sources.has(copy.from.split('/')[0]))
  for (const [name, spec] of sources) {
    const fresh = syncSource(web, name, spec, commit, modified, report)
    const kept = new Set(fresh.map((copy) => copy.file))
    for (const [file, copy] of previous) {
      if (copy.from.startsWith(`${name}/`) && !kept.has(file) && !modified.has(file)) {
        fs.rmSync(resolve(web, file), { force: true })
        report.removed.push(file)
      }
    }
    copies.push(...fresh)
  }
  // 同步就是认可本地副本此刻的样子；尚未解决的冲突不能获得新的认可哈希。
  for (const [file, entry] of modified) {
    if (!sources.has(entry.from.split('/')[0])) continue
    const data = fs.readFileSync(resolve(web, file))
    if (data.includes(Buffer.from('<<<<<<< '))) {
      if (!report.conflicts.includes(file)) report.conflicts.push(file)
      continue
    }
    entry.sha256 = digest(data)
    if ('contains' in entry && !data.toString('utf8').includes(entry.contains)) {
      report.problems.push(`${file} 少了 ${entry.contains}`)
    }
  }
  ledger.copies = copies.sort((a, b) => (a.file < b.file ? -1 : a.file > b.file ? 1 : 0))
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
