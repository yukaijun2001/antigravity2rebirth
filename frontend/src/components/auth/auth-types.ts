export type AuthMode = "login" | "setup";

export interface AuthSubmitPayload {
  mode: AuthMode;
  username: string;
  password: string;
  password_confirm: string;
  remember: boolean;
}

export interface AuthSubmitResult {
  ok: boolean;
  message?: string;
}

export type AuthSubmitHandler = (
  payload: AuthSubmitPayload,
) => Promise<AuthSubmitResult> | AuthSubmitResult;
