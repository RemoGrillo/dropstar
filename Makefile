# make install     install system-wide (PREFIX=/usr/local, DESTDIR for packaging)
# make link        run from this checkout: links in ~/.local (launcher, menu entry, icon)
# make unlink      remove those links
PREFIX ?= /usr/local
APP_ID := io.github.remogrillo.dropstar
LOCAL := $(HOME)/.local

all:
	python3 -m compileall -q dropstar

install:
	install -Dm755 bin/dropstar -t $(DESTDIR)$(PREFIX)/bin
	install -Dm644 dropstar/*.py -t $(DESTDIR)$(PREFIX)/share/dropstar/dropstar
	install -Dm644 share/applications/$(APP_ID).desktop -t $(DESTDIR)$(PREFIX)/share/applications
	install -Dm644 share/icons/hicolor/scalable/apps/$(APP_ID).svg -t $(DESTDIR)$(PREFIX)/share/icons/hicolor/scalable/apps
	install -Dm644 LICENSE -t $(DESTDIR)$(PREFIX)/share/licenses/dropstar

uninstall:
	rm -f $(DESTDIR)$(PREFIX)/bin/dropstar $(DESTDIR)$(PREFIX)/share/applications/$(APP_ID).desktop \
	      $(DESTDIR)$(PREFIX)/share/icons/hicolor/scalable/apps/$(APP_ID).svg
	rm -rf $(DESTDIR)$(PREFIX)/share/dropstar $(DESTDIR)$(PREFIX)/share/licenses/dropstar

link:
	mkdir -p $(LOCAL)/bin $(LOCAL)/share/applications $(LOCAL)/share/icons/hicolor/scalable/apps
	ln -sf $(CURDIR)/bin/dropstar $(LOCAL)/bin/dropstar
	ln -sf $(CURDIR)/share/applications/$(APP_ID).desktop $(LOCAL)/share/applications/$(APP_ID).desktop
	ln -sf $(CURDIR)/share/icons/hicolor/scalable/apps/$(APP_ID).svg $(LOCAL)/share/icons/hicolor/scalable/apps/$(APP_ID).svg

unlink:
	rm -f $(LOCAL)/bin/dropstar $(LOCAL)/share/applications/$(APP_ID).desktop \
	      $(LOCAL)/share/icons/hicolor/scalable/apps/$(APP_ID).svg

.PHONY: all install uninstall link unlink
