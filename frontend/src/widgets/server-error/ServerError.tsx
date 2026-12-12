import type { ParseKeys } from "i18next";
import { RefreshCw, ServerCrash, Unplug, type LucideIcon } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Button } from "@shared/ui/Button";
import { FullScreenMessage } from "@widgets/full-screen-message/FullScreenMessage";

interface FullScreenErrorProps {
  icon: LucideIcon;
  eyebrowKey: ParseKeys;
  titleKey: ParseKeys;
  descriptionKey: ParseKeys;
}

function FullScreenError({ icon, eyebrowKey, titleKey, descriptionKey }: FullScreenErrorProps) {
  const { t } = useTranslation();

  return (
    <FullScreenMessage
      icon={icon}
      tone="error"
      eyebrow={t(eyebrowKey)}
      title={t(titleKey)}
      description={t(descriptionKey)}
      actions={
        <Button variant="glassSolid" icon={RefreshCw} onClick={() => window.location.reload()}>
          {t("errors.retry")}
        </Button>
      }
    />
  );
}

export function ServerError() {
  return (
    <FullScreenError
      icon={ServerCrash}
      eyebrowKey="errors.serverErrorEyebrow"
      titleKey="errors.serverErrorTitle"
      descriptionKey="errors.serverErrorDescription"
    />
  );
}

export function ServerUnreachable() {
  return (
    <FullScreenError
      icon={Unplug}
      eyebrowKey="errors.serverUnreachableEyebrow"
      titleKey="errors.serverUnreachableTitle"
      descriptionKey="errors.serverUnreachableDescription"
    />
  );
}
