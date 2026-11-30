import js from '@eslint/js'
import globals from 'globals'
import reactHooks from 'eslint-plugin-react-hooks'
import reactRefresh from 'eslint-plugin-react-refresh'
import tseslint from 'typescript-eslint'
import { defineConfig, globalIgnores } from 'eslint/config'

export default defineConfig([
  globalIgnores(['dist']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      js.configs.recommended,
      tseslint.configs.recommended,
      reactHooks.configs.flat.recommended,
      reactRefresh.configs.vite,
    ],
    languageOptions: {
      ecmaVersion: 2020,
      globals: globals.browser,
    },
  },
  // 设计档案（src/archive）的两条边界，约定见 .cursor/rules.md 第三章。
  {
    // 档案里的代码只依赖基础层（components、lib、hooks）和第三方库，
    // 用到的业务代码和示例数据都自带一份副本：正式代码怎么改都不会弄坏档案。
    files: ['src/archive/**/*.{ts,tsx}'],
    rules: {
      'no-restricted-imports': [
        'error',
        {
          patterns: [
            {
              group: [
                '@/features/**',
                '@/pages/**',
                '@/mock/**',
                '@/stores/**',
                '@/layouts/**',
              ],
              message:
                '档案里的代码不能引用正式的业务代码和示例数据，请在 archive/<组件>/ 里带一份当时的副本。',
            },
          ],
        },
      ],
    },
  },
  {
    // 档案以外的代码不引用档案。只有注册路由的 AppRouter 例外。
    files: ['src/**/*.{ts,tsx}'],
    ignores: ['src/archive/**', 'src/pages/AppRouter.tsx'],
    rules: {
      'no-restricted-imports': [
        'error',
        {
          patterns: [
            {
              group: ['@/archive', '@/archive/**', '**/archive/**'],
              message: '正式代码不能依赖档案（src/archive）里的代码。',
            },
          ],
        },
      ],
    },
  },
])
