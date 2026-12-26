---
type: How-to
title: "Set up Windows for herdr"
description: "Open links and show toasts on Windows, keep the distro running, and fix the active tab in Windows Terminal."
tags: ["windows", "wsl", "win-bridge"]
status: draft
generated: { by: claude-code/opus-5.6, at: "2026-12-25T19:15:01Z" }
---
Three fixes for a workbench in Windows Subsystem for Linux (WSL). Each one works without the others.

## Links and toasts on Windows

With WSL interop off, nothing in WSL can start a Windows program. By default, `xdg-open` copies the link for you to paste. The `o` key on the board and `gh --web` both use it. For a link already on screen, use Shift+click. Windows Terminal handles that itself.

`win-bridge` gets round this. Windows asks WSL what to open. Links then open in your Windows browser. Notifications from herdr and workshop show as Windows toasts, such as when an agent finishes.

### Turn it on

1. Run the setup in WSL. Without names, it allows links to `github.com` and the Jira site in your workshop config.

   ```bash
   ~/.config/herdr/bin/win-bridge setup
   ~/.config/herdr/bin/win-bridge setup github.com example.com  # or name the sites
   ```

2. Follow the steps it prints. Each has a number, and says PowerShell or WSL. You need no admin rights.
3. Set `delivery = "system"` under `[ui.toast]` in the config of herdr. The setup says so if it is missing.
4. Run `win-bridge status`. It says whether Windows is listening. When it isn't, `xdg-open` copies links as before.

The PowerShell lines fetch a listener and register a scheduled task. The task runs the listener now and at every sign-in. `conhost --headless` hides it, so no window ever shows. The setup also prints how to remove it. It prints the task to [keep WSL running](#keep-wsl-running) too, with your distro filled in.

### Clicks on a toast

A click goes to the workspace in herdr. It also brings forward the window and tab of Windows Terminal that herdr is in. A toast with a PR has an Open PR button. A toast that two workspaces could match goes to the board.

`win-bridge` finds the tab by its title. To make sure it finds the right one, run herdr in a tab named `herdr`. Add a profile like this in Windows Terminal:

```json
{
  "name": "herdr",
  "tabTitle": "herdr",
  "suppressApplicationTitle": true,
  "commandline": "wsl.exe -d <distro> -- bash -lc herdr"
}
```

To open it with Windows Terminal, set `"startupActions": "new-tab -p herdr"`. Without such a tab, a click looks for the title that herdr sets. Next it looks for a tab named after the distro. If more than one fits, it picks the first.

### When no toast shows

- Keep a herdr window attached, as herdr sends nothing without one. It also sends nothing for the tab you are looking at.
- Toasts need PowerShell in FullLanguage mode. Check `$ExecutionContext.SessionState.LanguageMode`. In ConstrainedLanguage mode, links still open but toasts don't show.
- herdr sends toasts through `notify-send`. The install points that at `win-bridge`, unless you have a real one.

### How it works

- **The listener asks WSL.** A script on Windows asks for work over `localhost`, which WSL forwards by default. It needs no interop, admin rights, firewall rule or `/mnt/c`.
- **The setup limits the sites.** Windows opens `https` links to the sites from the setup and no others. Nothing in WSL can make it open anything else.
- **A web page can't send toasts or links.** They go to the `win-bridge` server in WSL through a folder, not over the port.
- **Clicks use a link type.** Windows PowerShell can't hear a click on its own toast. The listener registers a `win-bridge-<port>:` link type, and the click opens that. The link type is for you alone and needs no admin rights.

### More than one distro

Each distro gets its own listener. All distros share one network. The setup picks a free port for this one. It keeps that port when you run it again, and `WIN_BRIDGE_PORT` overrides it. The Windows folder, task and link type have the distro or port in their names. Two distros then never clash.

### Updates

You don't paste anything again after an update. An install restarts the server when `win-bridge` changed. Each answer from the server has the version of the current listener. An old listener then fetches itself again and hands over. A listener too old to do that needs one last paste.

## Keep WSL running

WSL stops a distro a while after its last terminal closes. That stops the timers of workshop and `win-bridge` too. A scheduled task that holds a hidden `sleep infinity` keeps the distro up from sign-in.

Paste this into PowerShell on Windows, with no admin rights. Use the name of your distro from `wsl -l -v`:

```powershell
$distro = "Ubuntu"
$run = New-ScheduledTaskAction -Execute conhost.exe -Argument "--headless wsl.exe -d $distro --exec sleep infinity"
$keep = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Seconds 0) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "WSL-KeepAlive-$distro" -Action $run -Trigger (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME) -Settings $keep -Force > $null
Start-ScheduledTask -TaskName "WSL-KeepAlive-$distro"
```

To check, close each Linux window. Then run `wsl -l -v` in PowerShell. It still says Running.

- WSL stays in memory all day. To cap that, set `memory=` in `%UserProfile%\.wslconfig`.
- Nothing runs while Windows sleeps or after you sign out.
- To remove the task, run `Unregister-ScheduledTask "WSL-KeepAlive-$distro" -Confirm:$false`.

## Fix the unreadable active tab

This affects the `terminal` theme of herdr 0.9.5 in Windows Terminal. The text of the active tab is dark grey on blue.

herdr draws that text in its panel colour. This theme sets none, so herdr uses the colour of the divider lines. herdr also makes renamed tabs bold. Windows Terminal draws bold black as bright black by default, which is grey as well.

Do both of these:

1. Open `~/.config/herdr/config.toml`. Under your `[theme]` section, add:

   ```toml
   [theme.custom]
   panel_bg = "black"
   ```

2. In Windows Terminal, open Settings > Profiles > Defaults > Appearance. Set Intense text style to Bold font. Or add `"intenseTextStyle": "bold"` under `profiles.defaults` in `settings.json`.

The install doesn't make this change. It would break a config that already has `[theme.custom]`. It also suits no theme but `terminal`.

It has two side effects:

- Bold text in every terminal app stops turning brighter.
- The tab row can show as a darker strip. That happens in colour schemes where black differs from the background, such as Dark Modern.

Don't set `surface_dim` to fix the text, as it also recolours the divider lines. You can leave Windows Terminal alone if you set an exact colour, such as `panel_bg = "#1f1f1f"`. That colour ignores the colour scheme.
