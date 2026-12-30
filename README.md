<div align="center">
  <img src="icon.png" alt="Clinux" width="120" height="120">
  <h1>Clinux</h1>
  <p>Personal Linux cleaner, portable app manager, AI skill switcher, and dotfiles dashboard.</p>
</div>

## Features

- **Cleaner**: Purges package manager caches (Pacman, Yay, Flatpak, APT, DNF), Conda archives, dev caches (Pip, uv, Npm, Cargo, R), and system logs/trash. Shows exact sudo commands when root is needed.
- **App Manager**: Installs `.tar.gz`, `.tar.xz`, and `.zip` binaries into `~/.local/opt/` with desktop menu entries and `$PATH` symlinks.
- **AI & Skills**: Toggles agent skills on/off across Claude Code, Antigravity, and Codex. Can prune Hugging Face, PyTorch, and Ollama model weights and session logs.
- **Dotfiles**: GUI Stow against `~/.dotfiles`.
- **AgentBlock**: Hides private folders from chosen apps and terminal commands. Needs [Firejail](https://firejail.wordpress.com/). Stops normal access, not a program actively trying to escape. Snap and Flatpak apps are not supported. Can also add the folders to Claude Code's deny list.
- **Setup**: Lists the tools Clinux uses, shows which are missing, and gives the install command for Arch, Debian/Ubuntu or Fedora.

![The Cleaner page](image/README/cleaner.png)

![The AgentBlock page](image/README/agentblock.png)

## Start

Python 3.8+ only.

```bash
curl -fsSL https://raw.githubusercontent.com/aradar46/Clinux/main/install.sh | bash
```

Or manually:

```bash
git clone https://github.com/aradar46/Clinux.git
cd Clinux
python3 app.py
```
 

## License

GPL-3.0
