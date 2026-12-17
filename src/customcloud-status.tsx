import { addEventListener, call, callable, removeEventListener } from "@decky/api";
import { playSectionClasses } from "@decky/ui";
import { useEffect, useState } from "react";
import { FaCloud, FaCloudDownloadAlt, FaCloudUploadAlt } from "react-icons/fa";
import { getSetting } from "./settings";

interface CustomCloudStatusProps {
    appId: number
}

const setStatus = callable<[newStatus: string], void>("set_status");

export default function CustomCloudStatus({appId}: CustomCloudStatusProps)
{
  const [isVisible, setIsVisible] = useState<boolean>(false);
  const [rcloneStatus, setRcloneStatus] = useState<string>("idle");
  const [rcloneProgress, setRcloneProgress] = useState<number | undefined>(undefined);
  const [statusText, setStatusText] = useState<React.ReactNode>("Idle");
  const [StatusIcon, setStatusIcon] = useState(() => FaCloud)

  useEffect(() => {
    addEventListener("progress_event",updateProgress);

    const { unregister } = SteamClient.Apps.RegisterForAppDetails(appId, async (details) => {
        unregister();

        call<[appDetails: any], void>("update_app_info",details);

        Promise.all([getSetting(appId,"sync_config_before_game",false),getSetting(appId,"sync_save_before_game",false),getSetting(appId,"sync_config_after_game",false),getSetting(appId,"sync_save_after_game",false)]).then(async (settings) => {
          if(settings.some(setting => setting == true)) setIsVisible(true);

          let currentStatus = await updateRcloneStatus();

          const checkConfig = settings[0] || settings[2];
          const checkSave = settings[1] || settings[3];

          if((checkConfig || checkSave) && currentStatus == "idle")
          {
            console.log("Preparing checking", appId);
            setStatusText("Checking")
            await call<[checkConfig: boolean, checkSave: boolean], any>("rclone_check", checkConfig, checkSave);
            console.log("Checking", appId,"complete");
            
            let finalStatus = await updateRcloneStatus();

            //Front-facing display remains independent of backend status, at least temporarily
            if(finalStatus == "sync_error") setStatusText("Sync error");
            else if(finalStatus == "out_of_sync") setStatusText("Out of sync");
            else setStatusText("Up to date");

            //Set backend status back to idle so that other parts can work again
            setStatus("idle");
          }
        })
    })

    return () => {
      setStatus("idle");
      updateRcloneStatus();
      unregister();
      removeEventListener("progress_event",updateProgress);
    }
  },[])

  function updateProgress(newProgress: number,_: number,_2: string,_3: string)
  {
    updateRcloneStatus();
    setRcloneProgress(newProgress);
  }

  const updateRcloneStatus = async() =>
  {
      let newStatus = await call<[], string>("get_status");

      setRcloneStatus(newStatus);

      return newStatus;
  }

  useEffect(() => {
    if(rcloneStatus.startsWith("uploading"))
    {
      setStatusIcon(() => FaCloudUploadAlt);
      setStatusText((rcloneProgress != undefined) ? `Uploading (${Math.floor(rcloneProgress)}%)` : "Uploading");
    }
    else if(rcloneStatus.startsWith("downloading"))
    {
      setStatusIcon(() => FaCloudDownloadAlt);
      setStatusText((rcloneProgress != undefined) ? `Downloading (${Math.floor(rcloneProgress)}%)` : "Downloading");
    }
    else if(rcloneStatus == "sync_error")
    {
      setStatusIcon(() => FaCloud);
      setStatusText("Sync error");
    }
    else if(rcloneStatus == "out_of_sync")
    {
      setStatusIcon(() => FaCloud);
      setStatusText("Out of sync");
    }
    else if(rcloneStatus == "sync_complete")
    {
      setStatusIcon(() => FaCloud);
      setStatusText("Up to date");
    }
  }, [rcloneStatus, rcloneProgress])

  if(isVisible == false) return null;

  return (
  <div className={playSectionClasses.CloudStatusRow}>
    <div className={playSectionClasses.GameStat}>
      <div className={playSectionClasses.GameStatIconForced}>
        <StatusIcon size="26px" />
        </div>
        <div className={playSectionClasses.GameStatRight}>
          <div className={playSectionClasses.PlayBarLabel}>CustomCloud Status</div>
          <div className={playSectionClasses.PlayBarDetailLabel}>{statusText}</div>
        </div>
    </div>
  </div>
  )
}