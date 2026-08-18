'use strict';

const { RuleTester } = require('eslint');
const rule = require('../no-raw-hangul');

const ruleTester = new RuleTester({
  parserOptions: {
    ecmaVersion: 2022,
    sourceType: 'module',
    ecmaFeatures: { jsx: true },
  },
});

ruleTester.run('no-raw-hangul', rule, {
  valid: [
    // The convention the rule exists to enforce.
    { code: 'const label = t("story_splitter_title");' },
    { code: 'const el = <p>{t("large_input_warning")}</p>;' },

    // Comments are never visited.
    { code: '// 생성 조건 bar (#594)\nconst n = 1;' },
    { code: '/** Scene whose detail panel is open in the 스크립트 table. */\nconst n = 1;' },
    { code: 'const el = <div>{/* 참조 뷰 header (#596) */}</div>;' },

    // Regex — `가-힣` is a character range.
    { code: 'const re = /(\\d+)\\s*(?:sec|초)/;' },
    { code: 'const re = new RegExp("[^a-zA-Z0-9가-힣]", "i");' },
    { code: 'const re = new RegExp(`(^|[^a-zA-Z0-9가-힣])${id}`, "i");' },

    // Asset paths: the Korean is a filename on disk.
    { code: 'const p = "/samples/내 딸이 검술천재.txt";' },
    { code: 'const p = "/samples/thumbnails/손님.jpg";' },
    { code: 'const p = `/samples/${slug}/레벨업하는 무신님.txt`;' },

    // No Korean at all.
    { code: 'const label = "Generate all";' },
    { code: 'const el = <button>Generate</button>;' },
  ],

  invalid: [
    {
      code: 'const el = <p>대용량 입력</p>;',
      errors: [{ messageId: 'rawHangul' }],
    },
    {
      code: 'alert("파일이 너무 큽니다 (최대 10MB)");',
      errors: [{ messageId: 'rawHangul' }],
    },
    {
      code: 'const el = <input placeholder="흐름을 적어주세요..." />;',
      errors: [{ messageId: 'rawHangul' }],
    },
    {
      // The `phrase() || "Korean fallback"` pattern the epic is removing.
      code: 'const label = phrase(dictionary, "confirm_delete_title", language) || "삭제 확인";',
      errors: [{ messageId: 'rawHangul' }],
    },
    {
      // Template literals report on the quasi that carries the Korean.
      code: 'const length = `${duration}초`;',
      errors: [{ messageId: 'rawHangul' }],
    },
    {
      // Column-header aliases are non-UI but still report — they take an explicit disable.
      code: 'const i = findIdx(["Scene", "씬", "시나리오"]);',
      errors: [{ messageId: 'rawHangul' }, { messageId: 'rawHangul' }],
    },
    {
      // Standalone compatibility jamo.
      code: 'const el = <span>ㄱ</span>;',
      errors: [{ messageId: 'rawHangul' }],
    },
  ],
});
