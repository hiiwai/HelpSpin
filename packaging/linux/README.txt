HelSpin for Linux (64-bit Intel/AMD)
====================================

Install, for your user only, without administrator rights:

    ./install.sh

Then start HelSpin from the applications menu, or type helspin. If that
command is not found, log out and in again, or use ~/.local/bin/helspin.

To try it without installing:

    ./HelSpin

To remove it:

    ~/.local/opt/HelSpin/uninstall.sh

No Python or conda is needed. The Qt libraries in _internal/PySide6 are
separate files and may be replaced with your own build (LGPL, see NOTICE).
