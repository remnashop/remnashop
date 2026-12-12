import { ArrowLeft, RefreshCw, TriangleAlert } from "lucide-react";
import { useEffect } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useRouteError } from "react-router-dom";

import { Button } from "@shared/ui/Button";
import { EYEBROW_TYPE_CLASS, MESSAGE_TITLE_CLASS } from "@shared/ui/classes";
import { FullScreenMessage } from "@widgets/full-screen-message/FullScreenMessage";

function useLoggedRouteError() {
  const error = useRouteError();
  useEffect(() => console.error(error), [error]);
}

/** Root errorElement: whatever broke outside a dashboard page, the shell included. */
export function AppRouteError() {
  const { t } = useTranslation();
  useLoggedRouteError();

  return (
    <FullScreenMessage
      icon={TriangleAlert}
      tone="error"
      eyebrow={t("errors.crashEyebrow")}
      title={t("errors.crashTitle")}
      description={t("errors.crashDescription")}
      actions={
        <Button variant="glassSolid" icon={RefreshCw} onClick={() => window.location.reload()}>
          {t("errors.reload")}
        </Button>
      }
    />
  );
}

/** errorElement of the dashboard pages: the sidebar and header stay, so another page is one click away. */
export function PageRouteError() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  useLoggedRouteError();

  return (
    // the full-screen message stacked as on a phone, centered in the page area
    <div className="flex flex-1 flex-col items-center justify-center gap-5 px-4 py-12 text-center">
      <TriangleAlert className="size-24 text-error drop-shadow-[0_0_32px_currentColor]" strokeWidth={1.25} />
      <span className={`${EYEBROW_TYPE_CLASS} text-error`}>{t("errors.pageCrashEyebrow")}</span>
      <h2 className={MESSAGE_TITLE_CLASS}>{t("errors.crashTitle")}</h2>
      <p className="max-w-md text-base text-muted-foreground">{t("errors.crashDescription")}</p>
      <div className="flex flex-wrap justify-center gap-2">
        {window.history.length > 1 && (
          <Button variant="glass" icon={ArrowLeft} onClick={() => navigate(-1)}>
            {t("errors.back")}
          </Button>
        )}
        <Button variant="glassSolid" icon={RefreshCw} onClick={() => window.location.reload()}>
          {t("errors.reload")}
        </Button>
      </div>
    </div>
  );
}
