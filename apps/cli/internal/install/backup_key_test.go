package install

import (
	"context"
	"encoding/base64"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// 백업 복구키 수용 계약의 형식 근거 (2026-12-21 확인):
//   - 공식 문서 https://age-encryption.org/pq-warning — 안전(포스트양자) 키 프리픽스
//     목록: 시크릿 `AGE-SECRET-KEY-PQ-1…`, 공개 수신자 `age1pq1…`. 고전 키는
//     `AGE-SECRET-KEY-1…`/`age1…`(두 번째 1 없음)로 구분한다.
//   - age v1.4.0 릴리스 노트(2026-12-01) — "age-keygen now defaults to post-quantum
//     keys". age-keygen v1.4.0부터 기본 시크릿이 포스트양자 혼합(ML-KEM-768+X25519)으로
//     바뀌면서 고전 프리픽스만 기대하던 검증이 정상 생성 키를 거부했다(카드 t_87edc965).
//   - 컨테이너 실측(postgres:16-alpine 기준 Alpine 3.25 community age v1.4.0-r0):
//     `age-keygen`의 stdout은 `# created: …`·`# public key: age1pq1…`·`AGE-SECRET-KEY-PQ-1…`
//     세 줄이고 시크릿은 한 줄이다. `Public key: …`는 stderr로 분리 출력된다.
//     아래 픽스처는 이 관측 형태를 따르며 페이로드만 합성이다(bech32 데이터 집합 안전 문자).
//
// 수신자 쪽 기존 판정(`age1` 접두, `^age1[a-z0-9]+$`)은 PQ 공개키(`age1pq1…`)도 이미
// 통과함을 같은 실측으로 확인했다 — 이 테스트들은 그 호환을 고정한다.
var (
	classicSecretLine = "AGE-SECRET-KEY-1" + strings.Repeat("q", 52)
	classicRecipient  = "age1" + strings.Repeat("q", 58)
	pqSecretLine      = "AGE-SECRET-KEY-PQ-1" + strings.Repeat("q", 52)
	pqRecipient       = "age1pq1" + strings.Repeat("q", 1951)
)

// ageKeygenBlob은 age-keygen이 표준 출력으로 내보내는 형태(주석 두 줄 + 시크릿 한 줄)를
// 만든다. CLI는 이 전문을 캡처해 검증하고, 그대로 공개키 파생(`age-keygen -y`)의 stdin과
// 저장 파일(BACKUP_AGE_IDENTITY_BASE64 디코딩 결과)에 사용한다.
func ageKeygenBlob(secretLine, recipient string) string {
	return "# created: 2026-12-21T16:28:19Z\n# public key: " + recipient + "\n" + secretLine + "\n"
}

// backupKeyRunner는 ensureBackupKey가 내보내는 두 compose 호출(age-keygen 생성,
// age-keygen -y 파생)에 답하고 명령과 stdin을 기록한다. 그 외 명령은 출력 없이 성공한다.
type backupKeyRunner struct {
	identityOutput  string
	recipientOutput string
	commands        []Command
	inputs          []string
}

func (r *backupKeyRunner) Run(_ context.Context, c Command) ([]byte, error) {
	r.commands = append(r.commands, c)
	input := ""
	if c.Input != nil {
		data, _ := io.ReadAll(c.Input)
		input = string(data)
	}
	r.inputs = append(r.inputs, input)
	if !strings.Contains(strings.Join(c.Args, " "), "--entrypoint age-keygen") {
		return nil, nil
	}
	if len(c.Args) > 0 && c.Args[len(c.Args)-1] == "-y" {
		return []byte(r.recipientOutput), nil
	}
	return []byte(r.identityOutput), nil
}

func backupKeyState(t *testing.T, root string) State {
	t.Helper()
	if err := os.MkdirAll(filepath.Join(root, ".railwait"), 0o700); err != nil {
		t.Fatal(err)
	}
	return State{
		Path:          root,
		Project:       "railwait-backup-key-test",
		DockerContext: "default",
		ComposeFile:   filepath.Join(root, "compose.yml"),
		Profiles:      []string{"backup"},
	}
}

func TestEnsureBackupKeyAcceptsPostQuantumKeygenOutput(t *testing.T) {
	root := t.TempDir()
	runner := &backupKeyRunner{
		identityOutput:  ageKeygenBlob(pqSecretLine, pqRecipient),
		recipientOutput: pqRecipient + "\n",
	}
	i := Installer{Runner: runner}
	if err := i.ensureBackupKey(context.Background(), backupKeyState(t, root)); err != nil {
		t.Fatalf("age 1.4 포스트양자 복구키 생성이 거부되었습니다: %v", err)
	}
	data, err := os.ReadFile(filepath.Join(root, ".railwait", "backup.env"))
	if err != nil {
		t.Fatal(err)
	}
	values, err := ParseEnv(string(data))
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := base64.StdEncoding.DecodeString(values["BACKUP_AGE_IDENTITY_BASE64"])
	if err != nil {
		t.Fatal(err)
	}
	if string(decoded) != runner.identityOutput {
		t.Fatalf("저장된 identity가 생성 출력과 다릅니다:\n.want %q\n.got  %q", runner.identityOutput, string(decoded))
	}
	if values["BACKUP_AGE_RECIPIENT"] != pqRecipient {
		t.Fatalf("수신자가 생성 결과를 그대로 보존하지 않았습니다: %q", values["BACKUP_AGE_RECIPIENT"])
	}
	// 체인 계약: 공개키 파생(`-y`)의 stdin이 생성 그대로여야 하고, 생성 호출은 한 번만 나간다.
	generateCalls, deriveInputs := 0, []string{}
	for n, command := range runner.commands {
		if !strings.Contains(strings.Join(command.Args, " "), "--entrypoint age-keygen") {
			continue
		}
		if len(command.Args) > 0 && command.Args[len(command.Args)-1] == "-y" {
			deriveInputs = append(deriveInputs, runner.inputs[n])
			continue
		}
		generateCalls++
	}
	if generateCalls != 1 || len(deriveInputs) != 1 || deriveInputs[0] != runner.identityOutput {
		t.Fatalf("생성·파생 호출 체인이 깨졌습니다: 생성 %d건, 파생 입력 %d건", generateCalls, len(deriveInputs))
	}
}

func TestEnsureBackupKeyStillAcceptsClassicKeygenOutput(t *testing.T) {
	root := t.TempDir()
	runner := &backupKeyRunner{
		identityOutput:  ageKeygenBlob(classicSecretLine, classicRecipient),
		recipientOutput: classicRecipient + "\n",
	}
	i := Installer{Runner: runner}
	if err := i.ensureBackupKey(context.Background(), backupKeyState(t, root)); err != nil {
		t.Fatalf("고전(X25519) 복구키 생성이 거부되었습니다 — 무손상 계약: %v", err)
	}
	data, err := os.ReadFile(filepath.Join(root, ".railwait", "backup.env"))
	if err != nil {
		t.Fatal(err)
	}
	values, err := ParseEnv(string(data))
	if err != nil {
		t.Fatal(err)
	}
	if values["BACKUP_AGE_RECIPIENT"] != classicRecipient {
		t.Fatalf("고전 수신자가 보존되지 않았습니다: %q", values["BACKUP_AGE_RECIPIENT"])
	}
}

func TestEnsureBackupKeyRejectsNonKeygenOutput(t *testing.T) {
	cases := []struct {
		name      string
		identity  string
		recipient string
	}{
		{
			name:      "빈 출력",
			identity:  "",
			recipient: classicRecipient + "\n",
		},
		{
			name:      "공개키 줄만 유출된 출력",
			identity:  "Public key: " + classicRecipient + "\n",
			recipient: classicRecipient + "\n",
		},
		{
			// 행 시작이 아닌 중간 출현은 age-keygen 실제 출력에서 나오지 않는 형태다 —
			// 부분 문자열 일치가 아니라 행 단위 패밀리 프리픽스 계약으로 거부한다
			// (scripts/test-backup-restore.sh의 `/^AGE-SECRET-KEY-/p` sed 계약과 동일 기준).
			name: "비밀키 프리픽스가 행 중간에 있는 출력",
			identity: "# created: 2026-12-21T16:28:19Z\n" +
				"junk " + classicSecretLine + "\n",
			recipient: classicRecipient + "\n",
		},
		{
			name:      "8192바이트 초과 출력",
			identity:  strings.Repeat("q", 8193),
			recipient: classicRecipient + "\n",
		},
	}
	for _, testCase := range cases {
		t.Run(testCase.name, func(t *testing.T) {
			root := t.TempDir()
			runner := &backupKeyRunner{identityOutput: testCase.identity, recipientOutput: testCase.recipient}
			i := Installer{Runner: runner}
			if err := i.ensureBackupKey(context.Background(), backupKeyState(t, root)); err == nil {
				t.Fatal("비정상 생성 출력인데 오류 없이 통과했습니다")
			}
			if _, statErr := os.Lstat(filepath.Join(root, ".railwait", "backup.env")); statErr == nil {
				t.Fatal("거부된 생성 결과가 backup.env로 저장되었습니다")
			}
		})
	}
}

func TestEnsureBackupKeyReusesPreplacedBackupEnvFile(t *testing.T) {
	for _, format := range []struct {
		name      string
		secret    string
		recipient string
	}{
		{name: "고전 형식 사전 배치", secret: classicSecretLine, recipient: classicRecipient},
		{name: "포스트양자 형식 사전 배치", secret: pqSecretLine, recipient: pqRecipient},
	} {
		t.Run(format.name, func(t *testing.T) {
			root := t.TempDir()
			state := backupKeyState(t, root)
			encoded := base64.StdEncoding.EncodeToString([]byte(ageKeygenBlob(format.secret, format.recipient)))
			preplaced := "BACKUP_AGE_IDENTITY_BASE64='" + encoded + "'\nBACKUP_AGE_RECIPIENT='" + format.recipient + "'\n"
			if err := os.WriteFile(filepath.Join(root, ".railwait", "backup.env"), []byte(preplaced), 0o600); err != nil {
				t.Fatal(err)
			}
			runner := &backupKeyRunner{}
			i := Installer{Runner: runner}
			if err := i.ensureBackupKey(context.Background(), state); err != nil {
				t.Fatalf("사전 배치 복구키 검증 실패: %v", err)
			}
			if len(runner.commands) != 0 {
				t.Fatalf("사전 배치 파일이 있는데 생성 경로를 탔습니다: %d건", len(runner.commands))
			}
		})
	}
	t.Run("수신자 접두가 잘못된 파일", func(t *testing.T) {
		root := t.TempDir()
		state := backupKeyState(t, root)
		encoded := base64.StdEncoding.EncodeToString([]byte(ageKeygenBlob(classicSecretLine, classicRecipient)))
		preplaced := "BACKUP_AGE_IDENTITY_BASE64='" + encoded + "'\nBACKUP_AGE_RECIPIENT='age9" + strings.Repeat("q", 58) + "'\n"
		if err := os.WriteFile(filepath.Join(root, ".railwait", "backup.env"), []byte(preplaced), 0o600); err != nil {
			t.Fatal(err)
		}
		runner := &backupKeyRunner{}
		i := Installer{Runner: runner}
		if err := i.ensureBackupKey(context.Background(), state); err == nil {
			t.Fatal("잘못된 수신자 접두인데 오류 없이 통과했습니다")
		}
	})
}
