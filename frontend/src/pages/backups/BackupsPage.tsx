import { useState } from "react";
import { useTranslation } from "react-i18next";

import { getBackupSettings, getBackupStats, resetBackupSettings, updateBackupSettings } from "@entities/backups/api";
import type { BackupSettings, UpdateBackupSettingsRequest } from "@entities/backups/api";
import { usePermissions } from "@entities/user/use-current-user";
import { BackupsCard } from "@pages/backups/BackupsCard";
import { RunsCard } from "@pages/backups/RunsCard";
import { S3SettingsCard } from "@pages/backups/S3SettingsCard";
import { useBackupRuns } from "@pages/backups/use-backup-runs";
import { getErrorMessage } from "@shared/api/http";
import { toast } from "@shared/lib/toast";
import { useAsyncResource } from "@shared/lib/use-async-resource";

type SettingsAction = "schedule" | "s3" | "reset";

export function BackupsPage() {
  const { t } = useTranslation();
  const permissions = usePermissions();
  const canCreateRun = permissions.includes("BACKUPS_RUN_CREATE");
  const canViewRuns = permissions.includes("BACKUPS_VIEW");
  const canViewSettings = permissions.includes("BACKUPS_SETTINGS_VIEW");
  const canViewStats = permissions.includes("BACKUPS_VIEW");

  const [settingsState, , setSaved] = useAsyncResource(
    (signal) => canViewSettings ? getBackupSettings(signal) : Promise.resolve(null),
    { deps: [canViewSettings] },
  );
  const saved = settingsState.kind === "ready" ? settingsState.data : null;
  const [scheduleEnabled, setScheduleEnabled] = useState<boolean | null>(null);
  const [pending, setPending] = useState<SettingsAction | null>(null);
  const [resetCount, setResetCount] = useState(0);
  const enabled = scheduleEnabled ?? saved?.enabled ?? false;

  // stats are decorative; the rest of the page stays usable without them
  const [statsState, loadStats] = useAsyncResource((signal) =>
    canViewStats ? getBackupStats(signal) : Promise.resolve(null),
  );
  const stats = statsState.kind === "ready" ? statsState.data : null;

  const runs = useBackupRuns(canViewRuns, loadStats);

  const writeSettings = async (action: SettingsAction, write: () => Promise<BackupSettings>) => {
    if (pending !== null) return false;
    setPending(action);
    try {
      setSaved(await write());
      if (action !== "s3") setScheduleEnabled(null);
      if (action === "reset") setResetCount((count) => count + 1);
      loadStats();
      toast.success(t(action === "reset" ? "backups.schedule.resetSuccess" : "backups.schedule.saved"));
      return true;
    } catch (error) {
      toast.error(getErrorMessage(error, t(action === "reset" ? "backups.schedule.resetError" : "backups.schedule.error")));
      return false;
    } finally {
      setPending(null);
    }
  };
  const saveSettings = (action: "schedule" | "s3", patch: UpdateBackupSettingsRequest) =>
    writeSettings(action, () => updateBackupSettings(patch));

  return (
    <div className="flex flex-col gap-5">
      {(canViewSettings || canCreateRun || canViewStats) && (
        <BackupsCard
          stats={stats}
          onRunStarted={runs.prepend}
          settingsState={settingsState}
          enabled={enabled}
          onEnabledChange={setScheduleEnabled}
          onSave={(patch) => saveSettings("schedule", patch)}
          onReset={() => writeSettings("reset", resetBackupSettings)}
          busy={pending !== null}
          saving={pending === "schedule"}
          resetting={pending === "reset"}
        />
      )}
      {canViewSettings && saved && (
        <S3SettingsCard
          key={resetCount}
          saved={saved}
          busy={pending !== null}
          saving={pending === "s3"}
          onSave={(patch) => saveSettings("s3", patch)}
          onRunStarted={runs.prepend}
        />
      )}
      {canViewRuns && <RunsCard runs={runs} onStatsChanged={loadStats} />}
    </div>
  );
}
