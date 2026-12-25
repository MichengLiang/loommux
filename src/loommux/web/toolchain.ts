import type { UserConfig } from 'vite-plus'

/*
 * lint 与格式的规则、门禁怎样记通过、逻辑的测试在哪里找、开发服务器怎样看出文件变了（showhouse 的 02 号书
 * :ref:`工具链从一个入口进` :ref:`通过记着它读过什么` 与:ref:`一条测试放在哪一层`）。Vite+ 只从 vite.config.ts 读这几样，而
 * vite.config.ts 是每个应用自己写的；它们要一字不改地拷走，所以另成这一个文件，由 vite.config.ts 引用。应用自己的事实
 * 不写在这里：多出来的层，在自己的 vite.config.ts 里接在 lint.overrides 后面。
 */

/*
 * package.json 的脚本经 vp run 跑时记下结果：缺省只记 vite.config.ts 里定义的任务，脚本不记。gate 的每一步都是脚本，
 * 不打开这一项，pnpm gate 每次全部重跑。
 */
export const run = {
  cache: { scripts: true },
} satisfies NonNullable<UserConfig['run']>

/*
 * 逻辑的测试只在 tests/ 里找（showhouse 的 02 号书 :ref:`一条测试放在哪一层`）。不写这一项时 Vitest 照缺省的名字找，
 * 会把 e2e/ 下 Playwright 的测试也加载进来，一次吃掉十来个 G 的内存。
 *
 * 一条测试也没有时算通过：新起的应用收掉演示以后 tests/ 可以是空的，门禁的链上这一步留着，写下第一条测试它就在
 * 门禁里。要人先拿掉这一步、有了测试再加回的话，忘了加回，测试就一直不在门禁里，也没有什么会红。
 */
export const test = {
  include: ['tests/**/*.test.ts'],
  passWithNoTests: true,
} satisfies NonNullable<UserConfig['test']>

/*
 * 开发服务器怎样看出文件变了：等文件静下来 60 毫秒才报（showhouse 的 02 号书 :ref:`工具链从一个入口进`）。监看报过一次以后，
 * 同一个文件 50 毫秒内再改的都扔掉、不补报，页面就停在半路的一版，重新加载也还是它；60 要比那 50 长。应用自己不看的目录，
 * 在 vite.config.ts 里接在它后面写 ignored。
 */
export const watch = {
  awaitWriteFinish: { stabilityThreshold: 60, pollInterval: 15 },
} satisfies NonNullable<NonNullable<UserConfig['server']>['watch']>

export const fmt = {
  singleQuote: true,
  semi: false,
} satisfies NonNullable<UserConfig['fmt']>

/*
 * 带着类型查（showhouse 的 02 号书 :ref:`工具链从一个入口进`）：漏写 await 的 Promise 这类错，不知道类型看不出；浏览器测试里
 * 漏了它，断言还没有结果，测试就过了。typeCheck 不开：类型由 tsc -b 查。查哪些目录写在 package.json 的 lint 里，每个应用不同。
 */
export const lint = {
  options: { typeAware: true },
  plugins: ['react', 'typescript', 'oxc', 'jsx-a11y'],
  jsPlugins: [
    'eslint-plugin-sonarjs',
    {
      name: 'vite-plus',
      specifier: 'vite-plus/oxlint-plugin',
    },
  ],
  ignorePatterns: ['src/components/ui/**', 'src/components/reui/**'],
  rules: {
    'react/rules-of-hooks': 'error',
    'react/exhaustive-deps': 'error',
    'react/only-export-components': [
      'warn',
      {
        allowConstantExport: true,
      },
    ],
    'no-unused-vars': [
      'warn',
      {
        ignoreRestSiblings: true,
      },
    ],
    complexity: [
      'warn',
      {
        max: 10,
      },
    ],
    'sonarjs/cognitive-complexity': ['warn', 15],
    'max-lines-per-function': [
      'warn',
      {
        max: 80,
        skipBlankLines: true,
        skipComments: true,
      },
    ],
    'max-lines': [
      'warn',
      {
        max: 400,
        skipBlankLines: true,
        skipComments: true,
      },
    ],
    'max-depth': [
      'warn',
      {
        max: 4,
      },
    ],
    'max-params': [
      'warn',
      {
        max: 4,
      },
    ],
    'vite-plus/prefer-vite-plus-imports': 'error',
  },
  overrides: [
    {
      files: ['src/components/**', 'src/hooks/use-mobile.ts'],
      rules: {
        complexity: 'off',
        'sonarjs/cognitive-complexity': 'off',
        'max-lines-per-function': 'off',
        'max-lines': 'off',
        'max-depth': 'off',
        'max-params': 'off',
        'react/only-export-components': 'off',
        'react/set-state-in-effect': 'off',
      },
    },
    {
      files: ['e2e/**', 'e2e-*/**', 'tests/**'],
      rules: {
        'max-lines-per-function': 'off',
        'max-lines': [
          'warn',
          {
            max: 800,
            skipBlankLines: true,
            skipComments: true,
          },
        ],
      },
    },
    {
      files: ['e2e/**/*.spec.ts', 'e2e-*/**/*.spec.ts'],
      rules: {
        'no-restricted-imports': [
          'error',
          {
            paths: [
              {
                name: '@playwright/test',
                importNames: ['test', 'expect'],
                message:
                  '从 ./test 导入 test 与 expect：那里的自动夹具在每条用例结束时核对页面上没有程序错误。',
              },
            ],
          },
        ],
      },
    },
    {
      files: ['src/**'],
      rules: {
        'no-restricted-imports': [
          'error',
          {
            patterns: [
              {
                group: ['@/mocks/*', '**/mocks/**'],
                message:
                  '应用不认识假接口：数据经请求取，形状在 @/biz/model；回答的是真是假，只有服务器与测试知道。',
              },
            ],
          },
        ],
      },
    },
    {
      files: ['src/mocks/**'],
      rules: {
        'no-restricted-imports': [
          'error',
          {
            patterns: [
              {
                group: ['@/**', '../**', '!../biz/model.ts'],
                message:
                  '假接口只认数据的形状 ../biz/model.ts：它跑在服务器与测试进程里，与页面之间只隔着网络。',
              },
            ],
          },
        ],
      },
    },
    {
      files: ['src/shell/**'],
      rules: {
        'no-restricted-imports': [
          'error',
          {
            patterns: [
              {
                group: ['@/pages/*', '@/setting-groups/**', '@/biz/*', '**/pages/**', '**/biz/**'],
                message:
                  '壳不认识页面与业务：它只提供槽（页头、内容列、侧栏），谁填进去是别人的事。',
              },
              {
                group: ['@/telemetry/*', '@/devtools/*', '**/telemetry/**', '**/devtools/**'],
                message:
                  '壳不认识遥测与开发工具：装不装由应用决定，组合根经 actions 把按钮交进来。',
              },
              {
                group: ['@/mocks/*', '**/mocks/**'],
                message:
                  '应用不认识假接口：数据经请求取，形状在 @/biz/model；回答的是真是假，只有服务器与测试知道。',
              },
            ],
          },
        ],
      },
    },
    {
      files: ['src/biz/**'],
      rules: {
        'no-restricted-imports': [
          'error',
          {
            patterns: [
              {
                group: [
                  '@/pages/*',
                  '@/setting-groups/**',
                  '@/shell/*',
                  '**/pages/**',
                  '**/shell/**',
                ],
                message: '业务组件不知道壳，也不知道页面：只许往下引 components。',
              },
              {
                group: ['@/mocks/*', '**/mocks/**'],
                message:
                  '应用不认识假接口：数据经请求取，形状在 @/biz/model；回答的是真是假，只有服务器与测试知道。',
              },
            ],
          },
        ],
      },
    },
    {
      files: ['src/settings/**'],
      rules: {
        'no-restricted-imports': [
          'error',
          {
            patterns: [
              {
                group: [
                  '@/pages/*',
                  '@/biz/*',
                  '@/shell/*',
                  '@/components/*',
                  '**/pages/**',
                  '**/biz/**',
                  '**/shell/**',
                  '**/components/**',
                ],
                message: '设置那一套是自包含的：只认 CSS 变量这层契约，不认我们的任何一层。',
              },
              {
                group: ['@/mocks/*', '**/mocks/**'],
                message:
                  '应用不认识假接口：数据经请求取，形状在 @/biz/model；回答的是真是假，只有服务器与测试知道。',
              },
            ],
          },
        ],
      },
    },
    {
      files: ['src/setting-groups/**'],
      rules: {
        'no-restricted-imports': [
          'error',
          {
            patterns: [
              {
                group: [
                  '@/shell/*',
                  '**/shell/**',
                  '**/pages/**',
                  '!@/pages/settings/commit-on-enter',
                  '!@/pages/settings/group',
                  '!@/pages/settings/row',
                  '!@/shell/segmented',
                ],
                message:
                  '应用自己的设置只认设置页的行与契约、壳的分段控件，不认识别的页面与壳：整组删掉，别处什么也不用改。',
              },
              {
                group: ['@/mocks/*', '**/mocks/**'],
                message:
                  '应用不认识假接口：数据经请求取，形状在 @/biz/model；回答的是真是假，只有服务器与测试知道。',
              },
            ],
          },
        ],
      },
    },
    {
      files: ['src/telemetry/**'],
      rules: {
        'no-restricted-imports': [
          'error',
          {
            patterns: [
              {
                group: [
                  '@/pages/*',
                  '@/biz/*',
                  '@/shell/*',
                  '**/pages/**',
                  '**/biz/**',
                  '**/shell/**',
                ],
                message: '遥测不认识页面、业务与壳：它最先加载，引用谁，谁就跟着提前执行。',
              },
              {
                group: ['@/mocks/*', '**/mocks/**'],
                message:
                  '应用不认识假接口：数据经请求取，形状在 @/biz/model；回答的是真是假，只有服务器与测试知道。',
              },
            ],
          },
        ],
      },
    },
    {
      files: ['src/devtools/**'],
      rules: {
        'no-restricted-imports': [
          'error',
          {
            patterns: [
              {
                group: [
                  '@/pages/*',
                  '@/biz/*',
                  '@/shell/*',
                  '@/settings/*',
                  '@/components/*',
                  '**/pages/**',
                  '**/biz/**',
                  '**/shell/**',
                  '**/settings/**',
                  '**/components/**',
                ],
                message:
                  '开发工具的面板是自包含的：只读浏览器自己的 API，拷走的应用整个目录带走就能用，构建时整个目录被剥掉。',
              },
              {
                group: ['@/mocks/*', '**/mocks/**'],
                message:
                  '应用不认识假接口：数据经请求取，形状在 @/biz/model；回答的是真是假，只有服务器与测试知道。',
              },
            ],
          },
        ],
      },
    },
    {
      files: ['src/components/**'],
      rules: {
        'no-restricted-imports': [
          'error',
          {
            patterns: [
              {
                group: [
                  '@/pages/*',
                  '@/biz/*',
                  '@/shell/*',
                  '@/settings/*',
                  '**/pages/**',
                  '**/biz/**',
                  '**/shell/**',
                  '**/settings/**',
                ],
                message:
                  '进货的源码不认识我们的任何一层：它随 registry 整体替换，一旦反过来引用 pages，升级时会带走一段业务。',
              },
              {
                group: ['@/mocks/*', '**/mocks/**'],
                message:
                  '应用不认识假接口：数据经请求取，形状在 @/biz/model；回答的是真是假，只有服务器与测试知道。',
              },
            ],
          },
        ],
      },
    },
  ],
} satisfies NonNullable<UserConfig['lint']>
