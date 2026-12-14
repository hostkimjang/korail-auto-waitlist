// @vitest-environment-options {"url":"https://rail.example.org/"}
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { changeAdminSso, mapAdminSsoSettings, validIssuer } from "../src/api/adminSso";
import { AdminSsoSettings } from "../src/features/settings/AdminSsoSettings";
import { ssoPayload } from "./adminSsoFixtures";
import { jsonResponse, routeFetch } from "./serverSettingsFixtures";

const sessionInput = (): string => crypto.randomUUID();
const toggle = () => screen.findByRole("switch", { name: "SSO 사용" });
const passwordInput = () => screen.getByLabelText("로컬 관리자 비밀번호 확인");
const secretInput = () => screen.getByLabelText("클라이언트 비밀값");
const subjectInput = () => screen.getByLabelText("관리자 식별자 (sub)");
const apply = () => screen.getByRole("button", { name: "인증 후 적용" });

afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
  localStorage.clear();
});

describe("OIDC settings", () => {
  it("saves a dormant connection without storing sensitive values in the browser", async () => {
    const user = userEvent.setup();
    const snapshot = { ...ssoPayload(false), issuer_url: "", client_id: "", client_secret_configured: false, admin_subject_configured: false };
    let updated = false;
    const { requests } = routeFetch(({ method }) => {
      if (method === "GET") return jsonResponse(updated ? ssoPayload(false) : snapshot);
      updated = true;
      return jsonResponse({ action: "saved" });
    });
    const secret = sessionInput();
    const subject = sessionInput();
    const password = sessionInput();
    render(<AdminSsoSettings />);
    expect((await toggle()).matches(":checked")).toBe(false);
    await user.click(screen.getByRole("button", { name: "OIDC 연결 설정" }));
    await user.type(screen.getByLabelText("발급자 URL (Issuer)"), ssoPayload(false).issuer_url);
    await user.type(screen.getByLabelText("클라이언트 ID"), "railwait");
    await user.type(secretInput(), secret);
    await user.type(subjectInput(), subject);
    await user.type(passwordInput(), password);
    await user.click(screen.getByRole("button", { name: "연결 정보 저장" }));
    await screen.findByText(/연결 정보를 저장했습니다/);
    expect(requests[1]).toMatchObject({
      path: "/api/v1/auth/sso/settings", method: "POST",
      body: { enabled: false, revision: snapshot.revision, local_password: password, provider: {
        issuer_url: ssoPayload(false).issuer_url,
        client_id: "railwait", client_secret: secret, admin_subject: subject,
      } },
    });
    expect(requests.map((entry) => entry.method)).toEqual(["GET", "POST", "GET"]);
    for (const input of [secret, subject, password]) {
      expect(document.body.innerHTML + JSON.stringify([sessionStorage, localStorage])).not.toContain(input);
    }
  });

  it("retains configured secrets on enable and will not follow an untrusted redirect", async () => {
    const user = userEvent.setup();
    const { requests } = routeFetch(({ method }) => jsonResponse(method === "GET" ? ssoPayload(false) : {
      action: "verify", authorization_url: "https://other.example.org/connect/authorize?state=a",
    }));
    const password = sessionInput();
    render(<AdminSsoSettings />);
    await user.click(await toggle());
    expect(screen.getByText(ssoPayload(true).redirect_uri)).toBeTruthy();
    expect(screen.getByText(/\/backchannel-logout/)).toBeTruthy();
    expect(secretInput()).toHaveProperty("value", "");
    expect(subjectInput()).toHaveProperty("value", "");
    expect(apply()).toHaveProperty("disabled", true);
    await user.type(passwordInput(), password);
    await user.click(apply());
    await screen.findByRole("alert");
    expect(requests[1]?.body).toEqual({
      enabled: true, revision: ssoPayload(false).revision, local_password: password,
      provider: { issuer_url: ssoPayload(false).issuer_url, client_id: "railwait" },
    });
    expect(passwordInput()).toHaveProperty("value", "");
    expect(window.location.origin).toBe("https://rail.example.org");
  });

  it("requires fresh credentials when changing the client and discards edits on cancel", async () => {
    const user = userEvent.setup();
    const { requests } = routeFetch(() => jsonResponse(ssoPayload(true)));
    render(<AdminSsoSettings />);
    await toggle();
    await user.type(secretInput(), sessionInput());
    await user.type(screen.getByLabelText("클라이언트 ID"), "-new");
    expect(secretInput()).toHaveProperty("value", "");
    expect(apply()).toHaveProperty("disabled", true);
    await user.type(secretInput(), sessionInput());
    await user.type(subjectInput(), sessionInput());
    expect(apply()).toHaveProperty("disabled", false);
    await user.click(screen.getByRole("button", { name: "취소" }));
    expect(subjectInput()).toHaveProperty("value", "");
    expect(screen.getByLabelText("클라이언트 ID")).toHaveProperty("value", "railwait");
    expect(requests).toHaveLength(1);
  });

  it("submits only the mode and proof of the local password to turn SSO off", async () => {
    const user = userEvent.setup();
    const password = sessionInput();
    const { requests } = routeFetch(({ method }) => method === "GET"
      ? jsonResponse(ssoPayload(true)) : jsonResponse({ detail: "local_password_invalid" }, 403));
    render(<AdminSsoSettings />);
    await user.click(await toggle());
    expect(screen.queryByLabelText("클라이언트 비밀값")).toBeNull();
    await user.type(passwordInput(), password);
    await user.click(screen.getByRole("button", { name: "인증 후 SSO 끄기" }));
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("로컬 관리자 비밀번호"));
    expect(requests[1]?.body).toEqual({ enabled: false, revision: ssoPayload(true).revision, local_password: password });
  });

  it("prevents lockout when the administrator never enrolled a local password", async () => {
    const user = userEvent.setup();
    const { requests } = routeFetch(({ method }) => method === "GET"
      ? jsonResponse({ ...ssoPayload(true), local_password_configured: false })
      : jsonResponse({ detail: "sso_settings_changed" }, 409));
    render(<AdminSsoSettings />);
    await user.click(await toggle());
    const submit = screen.getByRole("button", { name: "인증 후 SSO 끄기" });
    expect(submit).toHaveProperty("disabled", true);
    const password = sessionInput();
    await user.type(screen.getByLabelText("새 로컬 관리자 ID"), "local.admin");
    await user.type(screen.getByLabelText("새 로컬 비밀번호"), password);
    const repeat = screen.getByLabelText("새 로컬 비밀번호 확인");
    await user.type(repeat, "different");
    expect(submit).toHaveProperty("disabled", true);
    await user.clear(repeat);
    await user.type(repeat, password);
    await user.click(submit);
    await screen.findByRole("alert");
    expect(requests[1]?.body).toEqual({
      enabled: false, revision: ssoPayload(true).revision, initial_username: "local.admin", local_password: password,
    });
    expect(repeat).toHaveProperty("value", "");
  });

  it("shows a read-only setting without a trusted HTTPS origin", async () => {
    routeFetch(() => jsonResponse({ ...ssoPayload(false), allowed_origins: [] }));
    render(<AdminSsoSettings />);
    expect((await toggle()).matches(":disabled")).toBe(true);
    expect(screen.queryByLabelText("클라이언트 비밀값")).toBeNull();
  });

  it("rejects malformed status, exposed credentials and inconsistent settings", () => {
    for (const change of [
      { client_secret: sessionInput() }, { admin_subject: sessionInput() }, { client_secret_configured: false },
      { redirect_uri: "https://elsewhere.example.org" }, { enabled: "true" }, { allowed_origins: ["http://example.org"] },
    ]) {
      expect(() => mapAdminSsoSettings({ ...ssoPayload(true), ...change })).toThrow();
    }
    for (const issuer of ["https://id.example.org", "https://id.example.org/tenant/", "https://id.example.org/team.v1"]) {
      expect(validIssuer(issuer)).toBe(true);
    }
    for (const address of ["http://dev/realms/r", "https://id/realms/..", "https://id/realms/r?", "https://user@id/realms/r"]) {
      expect(validIssuer(address)).toBe(false);
    }
  });

  it("accepts an OIDC authorization endpoint on the configured issuer origin", async () => {
    const params = new URLSearchParams({
      state: "setup." + "s".repeat(43), client_id: "railwait", response_type: "code", scope: "openid",
      redirect_uri: ssoPayload(true).redirect_uri, code_challenge_method: "S256", nonce: "n".repeat(43),
      code_challenge: "c".repeat(43), prompt: "login", max_age: "0",
    });
    const authorizationUrl = "https://sso.example.org/connect/authorize?" + params.toString();
    let destination = authorizationUrl;
    routeFetch(() => jsonResponse({ action: "verify", authorization_url: destination }));
    const verify = () => changeAdminSso(mapAdminSsoSettings(ssoPayload(true)), {
      enabled: false, localPassword: sessionInput(), provider: null,
    });
    expect(await verify()).toEqual({ action: "verify", authorizationUrl });
    for (const invalid of [
      authorizationUrl.replace("sso.example.org", "other.example.org"),
      authorizationUrl.replace("sso.example.org", "name@sso.example.org"),
      authorizationUrl.replace("prompt=login", "prompt=none"),
      authorizationUrl.replace("S256", "plain"),
      authorizationUrl.replace("rail.example.org", "outside.example.org"),
      authorizationUrl + "&state=second",
    ]) {
      destination = invalid;
      await expect(verify()).rejects.toThrow();
    }
  });
});
