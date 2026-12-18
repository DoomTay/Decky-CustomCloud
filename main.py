import os

# The decky plugin module is located at decky-loader/plugin
# For easy intellisense checkout the decky-loader code repo
# and add the `decky-loader/plugin/imports` path to `python.analysis.extraPaths` in `.vscode/settings.json`
import decky
import asyncio
import requests
import platform
import json
import re
import sys
import zipfile
import io
import yaml
from rclone import Rclone
from path_helper import PathHelper
from settings import SettingsManager

runtime_dir = os.environ["DECKY_PLUGIN_RUNTIME_DIR"]
settings_dir = os.environ["DECKY_PLUGIN_SETTINGS_DIR"]
log_dir = os.environ["DECKY_PLUGIN_LOG_DIR"]
rclone_path = os.path.join(runtime_dir,"rclone")
is_linux = sys.platform == "linux"

class Plugin:
    async def update_rclone(self):
        decky.logger.info("Downloading Rclone")

        try:
            machine = platform.machine().lower()

            if machine == "x86_64" or machine == "amd64": architecture = "amd64"
            elif machine == "x86" or machine == "i386" or machine == "i686": architecture = "386"
            elif machine == "arm64" or machine == "aarch64": architecture = "arm64"
            elif machine == "armv7l": architecture = "arm-v7"
            elif machine == "armv6l": architecture = "arm-v6"
            else:
                decky.logger.error("Unsupported architecture")
                    
                return {
                    "success": False,
                    "error": "Unsupported architecture"
                }
            
            if sys.platform == "linux": download = requests.get(f"https://downloads.rclone.org/rclone-current-linux-{architecture}.zip")
            elif sys.platform == "win32": download = requests.get(f"https://downloads.rclone.org/rclone-current-windows-{architecture}.zip")
            else:
                decky.logger.error("Unsupported OS")
    
                return {
                    "success": False,
                    "error": "Unsupported OS"
                }
            
            if download.status_code == 200:
                with zipfile.ZipFile(io.BytesIO(download.content), 'r') as zip_file:
                    info = zip_file.infolist()

                    rclone_binary_pointer = next((file for file in info if file.filename.endswith(("rclone","rclone.exe"))), None)

                    with zip_file.open(rclone_binary_pointer.filename) as rclone_binary:
                        filename = rclone_binary_pointer.filename[rclone_binary_pointer.filename.rfind("/") + 1:]
                        with open(os.path.join(runtime_dir,filename),"wb") as file:
                            file.write(rclone_binary.read())
                
                decky.logger.info("Rclone downloaded")
            return {
                "success": True,
                "status_code": download.status_code,
                "status_text": download.reason
            }
        except Exception as e:
            decky.logger.error(e)

            return {
                "success": False,
                "error": type(e).__name__
            }
    
    async def download_ludusavi_manifest(self):
        current_record = await self.get_ludusavi_download_record()

        decky.logger.info("Downloading Ludusavi manifest")
        try:
            download = requests.get("https://raw.githubusercontent.com/mtkennerly/ludusavi-manifest/master/data/manifest.yaml",headers = {"If-None-Match": current_record["etag"]})

            if download.status_code == 200:
                with open(os.path.join(runtime_dir,"ludusavi_manifest.yaml"),"wb") as file:
                    file.write(download.content)

                decky.logger.info("Manifest downloaded")
                download_record = SettingsManager(name="ludusavi_download", settings_directory=runtime_dir)

                download_record.setSetting("etag", download.headers["etag"])
                download_record.commit()
            elif download.status_code == 304:
                decky.logger.info("Manifest already up to date")

            return {
                "success": True,
                "status_code": download.status_code,
                "status_text": download.reason
            }
        except Exception as e:
            decky.logger.error(e)

            return {
                "success": False,
                "error": type(e).__name__
            }
        
    async def get_ludusavi_download_record(self):
        download_record = SettingsManager(name="ludusavi_download", settings_directory=runtime_dir)

        if not download_record.settings:
            download_record.setSetting("etag", "")
            download_record.commit()

        return download_record.settings

    async def get_status(self):
        return self.status

    async def set_status(self,status):
        self.status = status

    # Asyncio-compatible long-running code, executed in a task when the plugin is loaded
    async def _main(self):
        self.loop = asyncio.get_event_loop()
        decky.logger.info("Hello World!")

        self.global_settings = SettingsManager(name="settings", settings_directory=settings_dir)

        if not self.global_settings.settings:
            self.global_settings.setSetting("cloud_directory", "CustomCloud-Backup")
            self.global_settings.commit()

        self.app_settings = None
        self.sync_progress = 0
        self.status = "idle"

    async def set_default_paths(self):
        default_paths = []

        manifest_path = os.path.join(runtime_dir,"ludusavi_manifest.yaml")

        if not os.path.exists(manifest_path):
            await self.download_ludusavi_manifest()

        if self.app_is_shortcut: self.app_settings.setSetting("shortcut_directory", self.shortcut_directory)

        with open (manifest_path, "r", encoding="utf-8") as file:
            decky.logger.info("Loading manifest")
            
            file_contents = file.read()
	
            decky.logger.info("Parsing manifest")
            
            pattern = r"^(\S.+:\n(?:^\s{1,10}.+\n?)*)"
            matches = re.findall(pattern, file_contents, flags=re.MULTILINE)
            
            decky.logger.info(f"Manifest parsed. Finding info for {self.app_name} app ID {self.current_app_id}")

            identifying_regex = rf"^\"?{self.app_name}\"?:$" if self.app_is_shortcut else rf"steam:\n\s+id:\s?{self.current_app_id}$"

            possible_entry = next((game for game in matches if bool(re.search(identifying_regex, game, flags=re.IGNORECASE | re.MULTILINE))), None)

            if(possible_entry):
                parsed_entry = yaml.safe_load(possible_entry)

                found_entry = next(iter(parsed_entry.values()))

                entry_alias = found_entry.get("alias")

                if entry_alias is not None:
                    decky.logger.info(f"Alias for {self.app_name} found. Pulling data from {entry_alias}")
                    alias_pointer = next((game for game in matches if bool(re.search(rf"^\"?{entry_alias}\"?:$", game, flags=re.MULTILINE))), None)
                    parsed_entry = yaml.safe_load(alias_pointer)
                    found_entry = next(iter(parsed_entry.values()))

                manifest_entry = next(iter(parsed_entry.keys()))
                default_game_folder = re.sub(r'[<>:\"\/\|\?*]', '', manifest_entry)

                self.app_settings.setSetting("game_folder", default_game_folder)
            else:
                decky.logger.info(f"Could not find entry for app ID {self.current_app_id}")

                default_paths = []
                default_game_folder = re.sub(r'[<>:\"\/\|\?*]', '', self.app_name) or f"game_{self.current_app_id}"

                self.app_settings.setSetting("paths", [])
                self.app_settings.setSetting("game_folder", default_game_folder)
                self.app_settings.commit()

                return {"paths": default_paths, "folder": default_game_folder, "shortcut_directory": self.shortcut_directory}
            
        paths = found_entry.get("files", [])

        if len(paths) == 0: return {"paths": [], "folder": default_game_folder, "shortcut_directory": self.shortcut_directory}

        # Half-Life 2 has its expansions "bundled" with the base game since the 20th anniversary update, and since they won't show up in the app list normally, we need to make sure we get the paths for those as well
        if self.current_app_id == 220:
            decky.logger.info("Half-Life 2 detected. Retrieving paths for other expansions")

            for expansion in [380,420,340]:
                hl2_expansion_entry = next((game for game in matches if bool(re.search(rf"steam:\n\s+id:\s?{expansion}$", game, flags=re.IGNORECASE))), None)
                hl2_expansion_entry_parsed = yaml.safe_load(hl2_expansion_entry)
                hl2_expansion_entry_data = next(iter(hl2_expansion_entry_parsed.values()))
                paths.update(hl2_expansion_entry_data["files"])
        
        decky.logger.info(f"App found under {manifest_entry}. Collating paths.")

        for possible_path,path_data in paths.items():
            if not self.app_is_installed and "<base>" in possible_path:
                continue

            if any(((when.get("os") == "linux" and self.app_is_native_linux) or (when.get("os") == "windows" and not self.app_is_native_linux) or when.get("store") == "steam") for when in path_data["when"]):
                whens = path_data["when"]
                store_agnostic = any(not when.get("store") for when in whens)
                steam_specific = any(when.get("store") and "steam" in when.get("store") for when in whens)

                if not store_agnostic and not steam_specific:
                    continue

                path_type = "configsave"

                if path_data.get("tags"):
                    if "config" in path_data["tags"] and "save" not in path_data["tags"]: path_type = "config"
                    elif "save" in path_data["tags"] and "config" not in path_data["tags"]: path_type = "save"

                default_paths.append({"path": possible_path, "type": path_type})

        decky.logger.info(f"Paths found. Added to defaults.")

        self.app_settings.setSetting("paths", default_paths)
        self.app_settings.commit()

        return {"paths": default_paths, "folder": default_game_folder, "shortcut_directory": self.shortcut_directory}

    async def get_global_setting(self, key):
        if not self.global_settings: return

        return self.global_settings.getSetting(key)
        
    async def set_global_setting(self, key, value):
        if not self.global_settings: return

        self.global_settings.setSetting(key, value)
        self.global_settings.commit()

    async def resolve_path(self, path):
        return PathHelper.resolve_path(path)
    
    async def update_app_info(self,appInfo):
        current_app_id = appInfo['unAppID']
        app_is_shortcut = 'strShortcutStartDir' in appInfo
        app_is_native_linux = "steamlinuxruntime" in appInfo['strCompatToolName'] or (app_is_shortcut and appInfo['strCompatToolName'] == "" and is_linux)
        app_install_path = appInfo['strInstallFolder']
        steamid64 = int(appInfo['strOwnerSteamID'])

        if app_is_shortcut: app_install_path = await self.get_app_setting(current_app_id,"shortcut_directory","")

        PathHelper.update_app_info(current_app_id,app_install_path,app_is_native_linux,steamid64)

    async def override_install_path(cls, new_install_path):
        PathHelper.override_install_path(new_install_path)

    async def get_app_settings(self,appInfo):
        self.app_settings = SettingsManager(name=f"settings_{appInfo['unAppID']}", settings_directory=settings_dir)
        self.current_app_id = appInfo['unAppID']
        self.app_name = appInfo['strDisplayName']
        self.app_is_shortcut = 'strShortcutStartDir' in appInfo
        self.shortcut_directory = appInfo.get('strShortcutStartDir', None)
        self.app_is_installed = (not self.app_is_shortcut and appInfo['iInstallFolder'] != -1) or self.app_is_shortcut
        self.app_is_native_linux = "steamlinuxruntime" in appInfo['strCompatToolName'] or (self.app_is_shortcut and appInfo['strCompatToolName'] == "" and is_linux)

        await self.update_app_info(appInfo)

        cloud_enabled_for_game = appInfo['bCloudEnabledForApp']

        if not self.app_settings.settings:
            self.app_settings.setSetting("sync_config_after_game", True)
            self.app_settings.setSetting("sync_config_before_game", not cloud_enabled_for_game)
            self.app_settings.setSetting("sync_save_after_game", True)
            self.app_settings.setSetting("sync_save_before_game", not cloud_enabled_for_game)
            self.app_settings.commit()

            await self.set_default_paths()
            
        return self.app_settings.settings

    async def get_app_setting(self,app_id,setting,default):
        self.app_settings = SettingsManager(name=f"settings_{app_id}", settings_directory=settings_dir)
        self.current_app_id = app_id

        if not self.app_settings.settings: return default

        return self.app_settings.getSetting(setting, default)
    
    async def set_app_setting(self, key, value):
        if not self.app_settings: return

        self.app_settings.setSetting(key, value)
        self.app_settings.commit()

    async def rclone_config(self, remote,state=None,result=None,all=False):
        config_params = [rclone_path, "config", "create", "customcloud-remote", remote, "config_is_local", "true", "--config", os.path.join(os.environ["DECKY_PLUGIN_SETTINGS_DIR"],"rclone.conf"), "-vv", "--non-interactive"]

        if state is not None and result is not None:
            if result.strip() == "": result = "null"

            config_params.extend(["--continue", "--state", state, "--result", result])

        if all is True: config_params.extend([ "--all"])

        config_init = await asyncio.create_subprocess_exec(*config_params, stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
        
        async def read_stream(stream,catch_regex=None):
            output = ""
            found_match = None

            while True:
                line = await stream.readline()
                if not line: break

                output += line.decode()

                if catch_regex:
                    stream_match = re.search(catch_regex, output)
                    
                    if stream_match:
                        found_match = stream_match.group()                        
                        break


            return output, found_match
        
        stdout_task = asyncio.create_task(read_stream(config_init.stdout))
        stderr_task = asyncio.create_task(read_stream(config_init.stderr,r"(https?://127\.0\.0\.1:\d+/auth\?state=\S+)"))

        _, oauth_url = await stderr_task

        if oauth_url:
            fake_web_event = {
                "Error": "",
                "Option":
                    {
                        "Type": "web",
                        "Value": oauth_url,
                    }
            }

            await decky.emit("config_event", fake_web_event)

        decky.logger.info(f"Found url: {oauth_url}")
        
        stdout, _ = await stdout_task

        decoded = json.loads(stdout)
        await decky.emit("config_event", decoded)

    async def rclone_get_backends(self):
        config_init = await asyncio.create_subprocess_exec(rclone_path, "config", "providers", stdout=asyncio.subprocess.PIPE)
        stdout, _ = await config_init.communicate()

        return json.loads(stdout.decode())

    async def rclone_check(self, check_config, check_save):
        await Rclone.start_rcd(self.current_app_id)
        
        check_batches = []

        game_cloud_folder = self.app_settings.getSetting("game_folder", f"game-{str(self.current_app_id)}")
        base_backup_path = self.global_settings.getSetting("cloud_directory", "CustomCloud-Backup")

        app_paths = self.app_settings.getSetting("paths",[])

        config_paths = [path for path in app_paths if path["type"] == "config"]
        save_paths = [path for path in app_paths if path["type"] == "save"]
        configsave_paths = [path for path in app_paths if path["type"] == "configsave"]

        if check_config and len(config_paths) > 0: check_batches.append(Rclone.check(config_paths,base_backup_path,game_cloud_folder,save_paths))
        if check_save and len(save_paths) > 0: check_batches.append(Rclone.check(save_paths,base_backup_path,game_cloud_folder,config_paths))
        if len(configsave_paths) > 0: check_batches.append(Rclone.check(configsave_paths,base_backup_path,game_cloud_folder))
        
        results = await asyncio.gather(*check_batches)

        decky.logger.debug(results)

        await Rclone.stop_rcd()
        
        if any(type(subresult["error"]) is str for result in results for subresult in result["results"]): self.status = "sync_error"
        elif all(subresult["status"] == "OK" for result in results for subresult in result["results"]): self.status = "sync_complete"
        else: self.status = "out_of_sync"

        return results
    
    async def get_rclone_log(self):
        no_log_file = "No log file available"
        if not getattr(self, "current_app_id", None): return no_log_file

        files = os.listdir(path=log_dir)

        log_files = [file for file in files if str(self.current_app_id) in file]

        log_index = len(log_files) - 1

        if log_index == -1: return no_log_file

        with open(os.path.join(log_dir,log_files[log_index]),"r") as file:
            return file.read()

    async def rclone_kill_rcd(self):
        await Rclone.stop_rcd()

    async def rclone_kill_all_jobs(self):
        if self.pull_task: self.pull_task.cancel()

        await Rclone.kill_all_jobs()
            
    async def get_current_app_id(self):
        return self.current_app_id

    async def get_app_is_native_linux(self):
        return self.app_is_native_linux
    
    # Function called first during the unload process, utilize this to handle your plugin being stopped, but not
    # completely removed
    async def _unload(self):
        decky.logger.info("Goodnight World!")
        pass

    # Function called after `_unload` during uninstall, utilize this to clean up processes and other remnants of your
    # plugin that may remain on the system
    async def _uninstall(self):
        decky.logger.info("Goodbye World!")
        pass

    async def start_timer(self):
        self.loop.create_task(self.long_running())

    async def rclone_push(self,push_config,push_save):
        self.sync_progress = None
        self.status = "uploading"

        await Rclone.start_rcd(self.current_app_id)

        game_cloud_folder = self.app_settings.getSetting("game_folder", f"game-{str(self.current_app_id)}")
        base_backup_path = self.global_settings.getSetting("cloud_directory", "CustomCloud-Backup")

        app_paths = self.app_settings.getSetting("paths",[])

        tasks = []

        if push_config:
            if not push_save: self.status = "uploading_config"
            tasks.append(Rclone.push_data("config",app_paths,base_backup_path,game_cloud_folder,True))
        if push_save:
            if not push_config: self.status = "uploading_save"
            tasks.append(Rclone.push_data("save",app_paths,base_backup_path,game_cloud_folder,not push_config))

        await asyncio.gather(*tasks)

        self.loop.create_task(self.update_progress())

    async def rclone_pull_coroutine(self,pull_config,pull_save):
        self.sync_progress = None
        self.status = "downloading"

        await Rclone.start_rcd(self.current_app_id)

        game_cloud_folder = self.app_settings.getSetting("game_folder", f"game-{str(self.current_app_id)}")
        base_backup_path = self.global_settings.getSetting("cloud_directory", "CustomCloud-Backup")
        game_backup_path = f"{base_backup_path}/{game_cloud_folder}"

        app_paths = self.app_settings.getSetting("paths",[])

        decky.logger.info("Retrieving folder list")
        folder_list = (await Rclone.rc_get_result("operations/list",[f"fs=customcloud-remote:", f"remote={game_backup_path}", f"_group=customcloud_list"])).get("list", [])
        decky.logger.info("Folder list acquired")

        tasks = []

        if pull_config:
            if not pull_save: self.status = "downloading_config"
            exclude_paths = [path["path"] for path in app_paths if path["type"] == "save"]
            tasks.append(Rclone.pull_paths([folder for folder in folder_list if folder["Name"].startswith("config-")],exclude_paths))
        if pull_save:
            if not pull_config: self.status = "downloading_save"
            exclude_paths = [path["path"] for path in app_paths if path["type"] == "config"]
            tasks.append(Rclone.pull_paths([folder for folder in folder_list if folder["Name"].startswith("save-")],exclude_paths))

        tasks.append(Rclone.pull_paths([folder for folder in folder_list if folder["Name"].startswith("configsave-")]))

        await asyncio.gather(*tasks)

        self.loop.create_task(self.update_progress())

    async def rclone_pull(self,pull_config,pull_save):
        self.pull_task = self.loop.create_task(self.rclone_pull_coroutine(pull_config,pull_save))

    async def update_progress(self):
        async def get_progress_data():
            return await Rclone.rc_get_result("core/stats")
            
        async def get_jobs():
            return await Rclone.rc_get_result("job/list")
        
        async def batch_job_status(jobs):
            if len(jobs) > 0:
                batch_jobs = []

                for job in jobs:
                    params = {
                        "_path": "job/status",
                        "jobid": job
                    }

                    batch_jobs.append(params)

                batch_json = json.dumps({"inputs": batch_jobs})

                return (await Rclone.rc_get_result("job/batch", ["--json", batch_json]))["results"]
            else: return []
        
        await decky.emit("progress_event", None, None, "Task still in progress")

        decky.logger.info("Beginning check loop")

        all_job_progress = len(Rclone.active_jobs)
        all_jobs_finished = all_job_progress == 0

        current_progress_data = await get_progress_data()
        
        if not current_progress_data.get("totalBytes") or (current_progress_data.get("totalBytes") and current_progress_data["totalBytes"] == 0): self.sync_progress = None
        else: self.sync_progress = (current_progress_data["bytes"] / current_progress_data["totalBytes"]) * 100

        while all_jobs_finished is False:
            all_job_progress = len(Rclone.active_jobs)
            all_jobs_finished = all_job_progress == 0

            if all_jobs_finished: break

            current_progress_data = await get_progress_data()

            if not current_progress_data.get("totalBytes") or (current_progress_data.get("totalBytes") and current_progress_data["totalBytes"] == 0): self.sync_progress = None
            else: self.sync_progress = (current_progress_data["bytes"] / current_progress_data["totalBytes"]) * 100

            await decky.emit("progress_event", None if self.sync_progress == None else min(self.sync_progress,99), current_progress_data["eta"], "Task still in progress")

            await asyncio.sleep(1)
        
        finished_job_ids = (await get_jobs()).get("finishedIds",[])
        finished_jobs = await batch_job_status(finished_job_ids)
        failed_jobs = [job for job in finished_jobs if job is not None and job.get("success") is not True and "job/" not in job.get("group") and job.get("group") != "customcloud_depth_check"]

        if len(failed_jobs) > 0:
            decky.logger.error(f"Failed jobs: {failed_jobs}")

            await decky.emit("progress_event", 100, 0, "Syncing complete with errors",failed_jobs[0]["error"])
        else: await decky.emit("progress_event", 100, 0, "Syncing complete")

        decky.logger.info("Cloud sync complete")
        self.status = "idle"
        await self.rclone_kill_rcd()
    
    # Migrations that should be performed before entering `_main()`.
    async def _migration(self):
        decky.logger.info("Migrating")
        # Here's a migration example for logs:
        # - `~/.config/decky-template/template.log` will be migrated to `decky.decky_LOG_DIR/template.log`
        decky.migrate_logs(os.path.join(decky.DECKY_USER_HOME,
                                               ".config", "decky-template", "template.log"))
        # Here's a migration example for settings:
        # - `~/homebrew/settings/template.json` is migrated to `decky.decky_SETTINGS_DIR/template.json`
        # - `~/.config/decky-template/` all files and directories under this root are migrated to `decky.decky_SETTINGS_DIR/`
        decky.migrate_settings(
            os.path.join(decky.DECKY_HOME, "settings", "template.json"),
            os.path.join(decky.DECKY_USER_HOME, ".config", "decky-template"))
        # Here's a migration example for runtime data:
        # - `~/homebrew/template/` all files and directories under this root are migrated to `decky.decky_RUNTIME_DIR/`
        # - `~/.local/share/decky-template/` all files and directories under this root are migrated to `decky.decky_RUNTIME_DIR/`
        decky.migrate_runtime(
            os.path.join(decky.DECKY_HOME, "template"),
            os.path.join(decky.DECKY_USER_HOME, ".local", "share", "decky-template"))
