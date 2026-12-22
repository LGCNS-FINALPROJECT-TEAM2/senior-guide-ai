// Shared Codex and Claude Code PreToolUse. Exit 2 blocks the tool call.
import { readFileSync } from "node:fs";

function block(reason) {
  process.stderr.write("팀 하네스가 막았습니다: " + reason + ". AGENTS.md 1절·5절을 보세요.\n");
  process.exit(2);
}

let input;
try {
  input = JSON.parse(readFileSync(0, "utf8"));
} catch {
  block("가드 입력을 읽을 수 없습니다");
}

if (
  typeof input?.tool_name !== "string" ||
  input.tool_input === null ||
  typeof input.tool_input !== "object" ||
  Array.isArray(input.tool_input)
) {
  block("가드 입력 형식이 올바르지 않습니다");
}

const { tool_name: tool, tool_input: args } = input;

function isProtectedPath(path) {
  if (typeof path !== "string") return false;
  const parts = path.toLowerCase().split(/[\\/]+/).filter(Boolean);
  const file = parts.at(-1) ?? "";
  const isEnvironmentFile = file === ".env" || file.startsWith(".env.");

  return (
    parts.includes("secrets") ||
    (isEnvironmentFile && !file.endsWith(".example")) ||
    /\.(pem|key|p12|pfx|jks|keystore)$/.test(file) ||
    /^id_(rsa|ed25519)$/.test(file)
  );
}

// Only literal README commands qualify. Inspect text, never resolve or open files.
function isEnvName(name) {
  return /^(?:\.\/)?\.env(?:\.[a-zA-Z0-9_-]+)*$/.test(name) &&
    !/\.(?:pem|key|p12|pfx|jks|keystore)$/i.test(name);
}

const composeActions = new Set(["up", "down", "start", "stop", "restart", "ps", "logs", "build", "pull"]);

function isEnvCommand(command) {
  const words = command.trim().split(/[ \t]+/);
  if (words[0] === "cp") {
    // PowerShell aliases cp to Copy-Item, where -n has different semantics.
    return tool === "Bash" && words.length === 4 && words[1] === "-n" &&
      isEnvName(words[3]) && words[2] === words[3] + ".example";
  }

  if (words[0] !== "docker" || words[1] !== "compose") return false;
  let hasEnv = false;
  let i = 2;
  while (words[i]?.startsWith("-")) {
    const flag = words[i++];
    if (flag === "--env-file" || flag.startsWith("--env-file=")) {
      const file = flag === "--env-file" ? words[i++] : flag.slice("--env-file=".length);
      if (hasEnv || !isEnvName(file)) return false;
      hasEnv = true;
    } else if (flag === "-f" || flag === "--file") {
      const file = words[i++];
      if (!/^(?:\.\/)?[\w.-]+\.ya?ml$/.test(file) || isProtectedPath(file)) return false;
    } else if (flag === "-p" || flag === "--project-name") {
      const project = words[i++];
      if (!/^[a-z0-9][a-z0-9_-]*$/.test(project ?? "") || isProtectedPath(project)) return false;
    } else {
      return false;
    }
  }
  const action = words[i++];
  if (!hasEnv || !composeActions.has(action)) return false;
  return words.slice(i).every(word =>
    (action === "up" && ["--build", "--wait", "-d", "--detach"].includes(word)) ||
    (/^[a-zA-Z0-9_][\w.-]*$/.test(word) && !isProtectedPath(word))
  );
}

function isEnvSequence(command) {
  // Reject quoting, redirection, substitution and mixed shell statements.
  return !/[^a-zA-Z0-9_./=& \t-]/.test(command) && command.split("&&").every(isEnvCommand);
}

const paths = [args.file_path, args.path, args.notebook_path];
if (tool === "Grep") paths.push(args.glob);
if (tool === "Glob") paths.push(args.pattern);
if (paths.some(isProtectedPath)) {
  block("비밀값 파일이나 폴더에 접근할 수 없습니다");
}

// Codex sends a patch as a string. Inspect paths, never the contents of a file.
if (tool === "apply_patch") {
  if (typeof args.command !== "string") block("패치 경로를 읽을 수 없습니다");
  const pathHeaders = /^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$/gm;
  const targets = Array.from(args.command.matchAll(pathHeaders), m => m[1].trim());
  if (!targets.length || targets.some(isProtectedPath)) {
    block("패치의 변경 경로를 확인하세요");
  }
}

if (tool === "Bash" || tool === "PowerShell") {
  if (typeof args.command !== "string") block("셸 명령을 읽을 수 없습니다");

  // Inspect command text only. The hook never executes this command or opens its files.
  const tokens = args.command.matchAll(/"([^"\r\n]*)"|'([^'\r\n]*)'|([^\s"'=;|&<>()]+)/g);
  const pathsInCommand = Array.from(tokens, token => token[1] ?? token[2] ?? token[3]);
  if (pathsInCommand.some(isProtectedPath) && !isEnvSequence(args.command)) {
    block("명령에 비밀값 파일이나 폴더가 들어 있습니다");
  }

  const push = /\bgit\s+push\b[^\r\n;&|]*/g;
  for (const [command] of args.command.matchAll(push)) {
    if (/\s(?:--force(?:-with-lease)?(?:=[^\s]+)?|-f)(?=\s|$)/.test(command)) {
      block("강제 푸시는 금지입니다");
    }
    if (/\s(?:--delete|-d)(?=\s|$)/.test(command)) {
      block("원격 브랜치 삭제를 확인하세요");
    }
    if (/(?:^|[\s:'"])(?:refs\/heads\/)?(?:main|master)(?=$|[\s'"])/.test(command)) {
      block("기본 브랜치에는 PR을 통해 반영합니다");
    }
  }

  if (/\bgit\s+branch\b[^\r\n;&|]*\s(?:--delete|-[dD])(?=\s|$)/.test(args.command)) {
    block("브랜치 삭제를 확인하세요");
  }

  if (/\bgit\s+[^\r\n;&|]*\s--no-verify(?=$|[\s;&|])/.test(args.command)) {
    block("Git 커밋 훅을 건너뛸 수 없습니다");
  }
}
