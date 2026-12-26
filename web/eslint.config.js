import hooks from 'eslint-plugin-react-hooks'
import { defineConfig } from 'eslint/config'
import ts from 'typescript-eslint'

const message = 'Use now() from src/now.ts, so that stories can fix the time.'

export default defineConfig(
  { ignores: ['node_modules/', 'dist/'] },
  ts.configs.recommended,
  hooks.configs.flat.recommended,
  {
    files: ['**/*.{ts,tsx}'],
    ignores: ['src/now.ts'],
    rules: {
      'no-restricted-syntax': [
        'error',
        { selector: 'NewExpression[callee.name="Date"][arguments.length=0]', message },
        { selector: 'CallExpression[callee.name="Date"]', message },
        { selector: 'MemberExpression[object.name="Date"][property.name="now"]', message },
      ],
    },
  },
)
