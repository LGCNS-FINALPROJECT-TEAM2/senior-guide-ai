@AGENTS.md

## Claude Code 전용

- 프로젝트 훅을 처음 사용할 때 Node.js가 실행되는지 확인한다. 설정에 지정된 훅은 프로젝트 루트의 .claude/hooks/guard.mjs다.
- 개발 시험에는 저장소의 예시값을 사용한다. 실제 환경 변수와 서명 키는 담당자가 주입하거나 확인한다.
- 개인 설정은 `.claude/settings.local.json`에 둔다. 팀 공용 금지는 개인 설정으로 풀지 않는다.
