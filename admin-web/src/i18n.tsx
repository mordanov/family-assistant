import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { ApiError } from "./api";

const en = {
  "app.title": "Miveralta Admin",
  "lang.label": "Language",

  "login.title": "Administrator sign in",
  "login.username": "Username",
  "login.password": "Password",
  "login.submit": "Sign in",
  "login.submitting": "Signing in…",
  "login.invalid": "Invalid username or password.",
  "login.sessionExpired": "Your session has expired. Please sign in again.",
  "login.androidDownload": "Download the Android app",
  "login.androidHint": "Scan the code with your phone or use the link to download the APK.",
  "login.androidQr": "Scan this QR code to download the Android app",

  "nav.enrollment": "Device Enrollment",
  "nav.members": "Members",
  "nav.devices": "Devices and Sessions",
  "nav.integrations": "Integrations",
  "nav.audit": "Audit Log",
  "nav.logout": "Sign out",
  "nav.signedInAs": "Signed in as {name}",

  "common.loading": "Loading…",
  "common.cancel": "Cancel",
  "common.confirm": "Confirm",
  "common.save": "Save",
  "common.retry": "Retry",
  "common.loadMore": "Load more",
  "common.empty": "Nothing here yet.",
  "common.never": "Never",
  "common.unknown": "Unknown",

  "enroll.title": "Device Enrollment",
  "enroll.codeLabel": "Enrollment code shown on the device",
  "enroll.codeHint": "12 digits, format NNNN-NNNN-NNNN",
  "enroll.lookup": "Find request",
  "enroll.reviewTitle": "Review request",
  "enroll.requestedName": "Requested name",
  "enroll.requestAge": "Requested",
  "enroll.expires": "Expires",
  "enroll.device": "Device",
  "enroll.osVersion": "Android version",
  "enroll.appVersion": "App version",
  "enroll.choice": "What should happen with this device?",
  "enroll.createNew": "Approve as a new family member",
  "enroll.attach": "Attach to an existing member",
  "enroll.memberName": "Member name",
  "enroll.pickMember": "Member",
  "enroll.pickMemberPlaceholder": "Choose a member…",
  "enroll.noActiveMembers": "There are no active members yet.",
  "enroll.approve": "Approve…",
  "enroll.reject": "Reject…",
  "enroll.startOver": "Enter another code",
  "enroll.confirmCreateTitle": "Approve new member?",
  "enroll.confirmCreateBody": "Create member “{name}” and give the device “{device}” access to the family assistant.",
  "enroll.confirmAttachTitle": "Attach device?",
  "enroll.confirmAttachBody": "Give the device “{device}” access as “{name}”.",
  "enroll.confirmApprove": "Approve",
  "enroll.confirmRejectTitle": "Reject request?",
  "enroll.confirmRejectBody": "The device “{device}” will not get access. The person can start a new request.",
  "enroll.confirmReject": "Reject",
  "enroll.approved": "Approved: “{device}” now belongs to {name}.",
  "enroll.rejected": "The request was rejected.",
  "enroll.pendingTitle": "Pending requests",
  "enroll.pendingEmpty": "No pending requests.",
  "enroll.pendingHint": "To approve a request, enter the code shown on that device.",

  "members.title": "Members",
  "members.name": "Name",
  "members.status": "Status",
  "members.devices": "Active devices",
  "members.created": "Created",
  "members.actions": "Actions",
  "members.rename": "Rename",
  "members.disable": "Disable",
  "members.enable": "Enable",
  "members.revokeSessions": "Sign out everywhere",
  "members.status.active": "Active",
  "members.status.disabled": "Disabled",
  "members.confirmDisableTitle": "Disable member?",
  "members.confirmDisableBody": "{name} will be signed out on all devices and cannot use the assistant until enabled again.",
  "members.confirmEnableTitle": "Enable member?",
  "members.confirmEnableBody": "{name} will be able to enroll devices and use the assistant again.",
  "members.confirmRevokeTitle": "Sign out everywhere?",
  "members.confirmRevokeBody": "All device sessions of {name} will be revoked. Devices must be enrolled again.",

  "devices.title": "Devices and Sessions",
  "devices.filter": "Member",
  "devices.allMembers": "All members",
  "devices.name": "Device",
  "devices.member": "Member",
  "devices.appVersion": "App version",
  "devices.enrolled": "Enrolled",
  "devices.lastSeen": "Last seen",
  "devices.status": "Status",
  "devices.status.active": "Active",
  "devices.status.revoked": "Revoked",
  "devices.revoke": "Revoke",
  "devices.confirmRevokeTitle": "Revoke device?",
  "devices.confirmRevokeBody": "The device “{device}” will lose access immediately.",

  "integrations.title": "Integrations",
  "integrations.provider": "Service",
  "integrations.scope": "Scope",
  "integrations.status": "Status",
  "integrations.account": "Account",
  "integrations.provider.google": "Google",
  "integrations.provider.movies": "Movies",
  "integrations.provider.kitchen": "Kitchen",
  "integrations.scope.user": "Personal",
  "integrations.scope.family": "Family",
  "integrations.status.not_configured": "Not configured",
  "integrations.status.disconnected": "Disconnected",
  "integrations.status.connected": "Connected",
  "integrations.status.needs_reauth": "Needs re-authorization",
  "integrations.status.error": "Error",

  "audit.title": "Audit Log",
  "audit.time": "Time",
  "audit.actor": "Actor",
  "audit.action": "Action",
  "audit.target": "Target",
  "audit.outcome": "Outcome",
  "audit.outcome.success": "Success",
  "audit.outcome.failure": "Failure",

  "error.rate_limited": "Too many attempts. Please wait a minute and try again.",
  "error.enrollment_unavailable": "No pending request matches this code. It may have expired, been cancelled, or been handled already.",
  "error.conflict": "This change conflicts with the current state (for example, the member is disabled). Refresh and try again.",
  "error.not_found": "Not found. It may have been removed.",
  "error.forbidden": "This action is not allowed. Try reloading the page.",
  "error.validation_error": "Please check the entered values.",
  "error.unauthorized": "Your session has expired. Please sign in again.",
  "error.unavailable": "The service is temporarily unavailable. Please try again later.",
  "error.not_implemented": "This feature is not available yet.",
  "error.network_error": "Cannot reach the server. Check your connection.",
  "error.generic": "Something went wrong. Please try again.",
} as const;

export type MessageKey = keyof typeof en;
type Dictionary = Record<MessageKey, string>;

const ru: Dictionary = {
  "app.title": "Miveralta Admin",
  "lang.label": "Язык",

  "login.title": "Вход администратора",
  "login.username": "Имя пользователя",
  "login.password": "Пароль",
  "login.submit": "Войти",
  "login.submitting": "Вход…",
  "login.invalid": "Неверное имя пользователя или пароль.",
  "login.sessionExpired": "Сессия истекла. Войдите снова.",
  "login.androidDownload": "Скачать приложение для Android",
  "login.androidHint": "Отсканируйте код телефоном или перейдите по ссылке, чтобы скачать APK.",
  "login.androidQr": "Отсканируйте QR-код, чтобы скачать приложение для Android",

  "nav.enrollment": "Подключение устройств",
  "nav.members": "Участники",
  "nav.devices": "Устройства и сессии",
  "nav.integrations": "Интеграции",
  "nav.audit": "Журнал аудита",
  "nav.logout": "Выйти",
  "nav.signedInAs": "Вы вошли как {name}",

  "common.loading": "Загрузка…",
  "common.cancel": "Отмена",
  "common.confirm": "Подтвердить",
  "common.save": "Сохранить",
  "common.retry": "Повторить",
  "common.loadMore": "Загрузить ещё",
  "common.empty": "Пока пусто.",
  "common.never": "Никогда",
  "common.unknown": "Неизвестно",

  "enroll.title": "Подключение устройств",
  "enroll.codeLabel": "Код подключения с экрана устройства",
  "enroll.codeHint": "12 цифр в формате NNNN-NNNN-NNNN",
  "enroll.lookup": "Найти запрос",
  "enroll.reviewTitle": "Проверка запроса",
  "enroll.requestedName": "Указанное имя",
  "enroll.requestAge": "Запрошено",
  "enroll.expires": "Истекает",
  "enroll.device": "Устройство",
  "enroll.osVersion": "Версия Android",
  "enroll.appVersion": "Версия приложения",
  "enroll.choice": "Что сделать с этим устройством?",
  "enroll.createNew": "Одобрить как нового участника семьи",
  "enroll.attach": "Привязать к существующему участнику",
  "enroll.memberName": "Имя участника",
  "enroll.pickMember": "Участник",
  "enroll.pickMemberPlaceholder": "Выберите участника…",
  "enroll.noActiveMembers": "Активных участников пока нет.",
  "enroll.approve": "Одобрить…",
  "enroll.reject": "Отклонить…",
  "enroll.startOver": "Ввести другой код",
  "enroll.confirmCreateTitle": "Одобрить нового участника?",
  "enroll.confirmCreateBody": "Создать участника «{name}» и дать устройству «{device}» доступ к семейному ассистенту.",
  "enroll.confirmAttachTitle": "Привязать устройство?",
  "enroll.confirmAttachBody": "Дать устройству «{device}» доступ от имени «{name}».",
  "enroll.confirmApprove": "Одобрить",
  "enroll.confirmRejectTitle": "Отклонить запрос?",
  "enroll.confirmRejectBody": "Устройство «{device}» не получит доступ. Пользователь сможет отправить новый запрос.",
  "enroll.confirmReject": "Отклонить",
  "enroll.approved": "Одобрено: «{device}» теперь принадлежит участнику {name}.",
  "enroll.rejected": "Запрос отклонён.",
  "enroll.pendingTitle": "Ожидающие запросы",
  "enroll.pendingEmpty": "Нет ожидающих запросов.",
  "enroll.pendingHint": "Чтобы одобрить запрос, введите код, показанный на устройстве.",

  "members.title": "Участники",
  "members.name": "Имя",
  "members.status": "Статус",
  "members.devices": "Активные устройства",
  "members.created": "Создан",
  "members.actions": "Действия",
  "members.rename": "Переименовать",
  "members.disable": "Отключить",
  "members.enable": "Включить",
  "members.revokeSessions": "Выйти на всех устройствах",
  "members.status.active": "Активен",
  "members.status.disabled": "Отключён",
  "members.confirmDisableTitle": "Отключить участника?",
  "members.confirmDisableBody": "{name} выйдет на всех устройствах и не сможет пользоваться ассистентом, пока его не включат снова.",
  "members.confirmEnableTitle": "Включить участника?",
  "members.confirmEnableBody": "{name} снова сможет подключать устройства и пользоваться ассистентом.",
  "members.confirmRevokeTitle": "Выйти на всех устройствах?",
  "members.confirmRevokeBody": "Все сессии устройств участника {name} будут отозваны. Устройства нужно будет подключить заново.",

  "devices.title": "Устройства и сессии",
  "devices.filter": "Участник",
  "devices.allMembers": "Все участники",
  "devices.name": "Устройство",
  "devices.member": "Участник",
  "devices.appVersion": "Версия приложения",
  "devices.enrolled": "Подключено",
  "devices.lastSeen": "Последняя активность",
  "devices.status": "Статус",
  "devices.status.active": "Активно",
  "devices.status.revoked": "Отозвано",
  "devices.revoke": "Отозвать",
  "devices.confirmRevokeTitle": "Отозвать устройство?",
  "devices.confirmRevokeBody": "Устройство «{device}» сразу потеряет доступ.",

  "integrations.title": "Интеграции",
  "integrations.provider": "Сервис",
  "integrations.scope": "Область",
  "integrations.status": "Статус",
  "integrations.account": "Аккаунт",
  "integrations.provider.google": "Google",
  "integrations.provider.movies": "Фильмы",
  "integrations.provider.kitchen": "Кухня",
  "integrations.scope.user": "Личная",
  "integrations.scope.family": "Семейная",
  "integrations.status.not_configured": "Не настроено",
  "integrations.status.disconnected": "Отключено",
  "integrations.status.connected": "Подключено",
  "integrations.status.needs_reauth": "Требуется повторная авторизация",
  "integrations.status.error": "Ошибка",

  "audit.title": "Журнал аудита",
  "audit.time": "Время",
  "audit.actor": "Кто",
  "audit.action": "Действие",
  "audit.target": "Объект",
  "audit.outcome": "Результат",
  "audit.outcome.success": "Успешно",
  "audit.outcome.failure": "Ошибка",

  "error.rate_limited": "Слишком много попыток. Подождите минуту и попробуйте снова.",
  "error.enrollment_unavailable": "Нет ожидающего запроса с этим кодом. Возможно, он истёк, отменён или уже обработан.",
  "error.conflict": "Изменение противоречит текущему состоянию (например, участник отключён). Обновите страницу и попробуйте снова.",
  "error.not_found": "Не найдено. Возможно, объект был удалён.",
  "error.forbidden": "Это действие запрещено. Попробуйте перезагрузить страницу.",
  "error.validation_error": "Проверьте введённые значения.",
  "error.unauthorized": "Сессия истекла. Войдите снова.",
  "error.unavailable": "Сервис временно недоступен. Попробуйте позже.",
  "error.not_implemented": "Эта функция пока недоступна.",
  "error.network_error": "Нет связи с сервером. Проверьте подключение.",
  "error.generic": "Что-то пошло не так. Попробуйте снова.",
};

export type Lang = "en" | "ru";
export const LANGS: readonly Lang[] = ["en", "ru"];
const DICTIONARIES: Record<Lang, Dictionary> = { en, ru };
const STORAGE_KEY = "miveralta-admin-lang";

export function detectLang(): Lang {
  const stored = localStorage.getItem(STORAGE_KEY);
  if (stored === "en" || stored === "ru") return stored;
  return navigator.language.toLowerCase().startsWith("ru") ? "ru" : "en";
}

export type Translate = (key: MessageKey, params?: Record<string, string | number>) => string;

export function translate(lang: Lang, key: MessageKey, params?: Record<string, string | number>): string {
  const text = DICTIONARIES[lang][key];
  return params ? text.replace(/\{(\w+)\}/g, (match, name: string) => String(params[name] ?? match)) : text;
}

const ERROR_KEYS: Record<string, MessageKey> = {
  rate_limited: "error.rate_limited",
  enrollment_unavailable: "error.enrollment_unavailable",
  conflict: "error.conflict",
  not_found: "error.not_found",
  forbidden: "error.forbidden",
  validation_error: "error.validation_error",
  unauthorized: "error.unauthorized",
  session_revoked: "error.unauthorized",
  unavailable: "error.unavailable",
  not_implemented: "error.not_implemented",
  network_error: "error.network_error",
};

export function errorMessage(t: Translate, error: unknown): string {
  const key = error instanceof ApiError ? ERROR_KEYS[error.code] : undefined;
  return t(key ?? "error.generic");
}

interface I18n {
  lang: Lang;
  setLang: (lang: Lang) => void;
  t: Translate;
  formatDateTime: (iso: string) => string;
  formatAge: (iso: string) => string;
}

const I18nContext = createContext<I18n | null>(null);

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(detectLang);

  const setLang = useCallback((next: Lang) => {
    localStorage.setItem(STORAGE_KEY, next);
    setLangState(next);
  }, []);

  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  const value = useMemo<I18n>(() => {
    const dateFormat = new Intl.DateTimeFormat(lang, { dateStyle: "medium", timeStyle: "short" });
    const relative = new Intl.RelativeTimeFormat(lang, { numeric: "auto" });
    return {
      lang,
      setLang,
      t: (key, params) => translate(lang, key, params),
      formatDateTime: (iso) => dateFormat.format(new Date(iso)),
      formatAge: (iso) => {
        const seconds = Math.round((new Date(iso).getTime() - Date.now()) / 1000);
        const abs = Math.abs(seconds);
        if (abs < 60) return relative.format(seconds, "second");
        if (abs < 3600) return relative.format(Math.round(seconds / 60), "minute");
        if (abs < 86400) return relative.format(Math.round(seconds / 3600), "hour");
        return relative.format(Math.round(seconds / 86400), "day");
      },
    };
  }, [lang, setLang]);

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18n {
  const value = useContext(I18nContext);
  if (!value) throw new Error("useI18n must be used inside I18nProvider");
  return value;
}

export function LanguageSwitcher() {
  const { lang, setLang, t } = useI18n();
  return (
    <div className="lang-switcher" role="group" aria-label={t("lang.label")}>
      {LANGS.map((code) => (
        <button
          key={code}
          type="button"
          className={code === lang ? "active" : ""}
          aria-pressed={code === lang}
          onClick={() => setLang(code)}
        >
          {code.toUpperCase()}
        </button>
      ))}
    </div>
  );
}
