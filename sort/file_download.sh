#!/bin/bash
# Downloads the library's Google Drive archives/folders into the inbox with gdown.
#   file_download.sh [DEST]   (default: ~/sound_library/_Inbox)
# sfx_sort.py runs this before every sort (see fetch_script in sfx_sort.toml).
# Links that finished downloading are recorded in DONE_FILE and skipped on later runs,
# because the sorter deletes archives after unpacking them. Delete a line there to fetch it again.
# Exits non-zero if any download failed.
set -u
export PATH="$PATH:$HOME/.local/bin"  # gdown via pipx/pip --user; cron has a minimal PATH
DEST="${1:-$HOME/sound_library/_Inbox}"
DONE_FILE="${SFX_FETCH_STATE:-$(dirname "$(readlink -f "$0")")/logs/downloaded.txt}"
command -v gdown >/dev/null || { echo "gdown not found (pipx install gdown)" >&2; exit 1; }
mkdir -p "$DEST" "$(dirname "$DONE_FILE")"
touch "$DONE_FILE"
echo "Downloading files from library repos into $DEST"

links_folders=()
links_archives=(
	"https://drive.google.com/file/d/14sVx-cL6QK5UbKomSk3ZXixoKJQhQgPD/view?usp=drive_link"
	"https://drive.google.com/file/d/1vWFBAY_FsKmGI5sSyzdTflwZHBgyrnRf/view?usp=drive_link"
	"https://drive.google.com/file/d/1koTflRF2LCZDv6CFeToHtAdOGMHK7Mk4/view?usp=drive_link"
	"https://drive.google.com/file/d/1ngdOP2ckGffOy8p8IKthqdVrFiyS0lvI/view?usp=drive_link"
	"https://drive.google.com/file/d/1vwco7omCIebhCtszdcVIZeQR2auptzPv/view?usp=drive_link"
	"https://drive.google.com/file/d/1GvRKq_urUOXZJ9kn5BF5RDllufsypLli/view?usp=drive_link"
	"https://drive.google.com/file/d/1VVb3OKBoWecb0cAMyh-h0d8RXxLemaZE/view?usp=drive_link"
	"https://drive.google.com/file/d/146Hi55sZmPpY8wmtwEYb1KzFMNI6T4ZR/view?usp=drive_link"
	"https://drive.google.com/file/d/1dOLoF7jw24z3VIW5Eeb1kbKAQsTIki1V/view?usp=drive_link"
	"https://drive.google.com/file/d/1NzDpsfmvi-viQZSS_y0T1lPfMSbEtbYy/view?usp=drive_link"
	"https://drive.google.com/file/d/1maIAH-7aKXu-SWS6mN8dj-LdbKYn2CTh/view?usp=drive_link"
	"https://drive.google.com/file/d/1ei8P0452zVL-yZ36b48bjgthzVYghs8K/view?usp=drive_link"
	"https://drive.google.com/file/d/1T7joyaAWrFSs-P3hynL6_t6zd1dkVU3p/view?usp=drive_link"
	"https://drive.google.com/file/d/1ZkcCuRj3D6AhzDWPtilv0pTF3U0h_NqC/view?usp=drive_link"
	"https://drive.google.com/file/d/10haG-1vAbD2j29WoTIzZRktYKa1llMX1/view?usp=drive_link"
	"https://drive.google.com/file/d/1sYJdR47XK7kx1VSZNEmUpeJ_HltBOp3i/view?usp=drive_link"
	"https://drive.google.com/file/d/1NjBj-DfsIgJ5EEgdcdfYXHJzM9JFEl_q/view?usp=drive_link"
	"https://drive.google.com/file/d/1VPMiRgqnqJeSYIPC9WqrDeqJ0uFi2cPr/view?usp=drive_link"
	"https://drive.google.com/file/d/1JI9V05t07dkvaxEAoqw9y5GlgObxXYOj/view?usp=drive_link"
	"https://drive.google.com/file/d/1XLJYbNyscZ7JV-c_r7nbqqnao_3ReE1G/view?usp=drive_link"
	"https://drive.google.com/file/d/1xRe9z76DREVE7J7GesQtCVa45L4kX54S/view?usp=drive_link"
	"https://drive.google.com/file/d/1TlDxdBEBW4cPYdqdUj-idETypieACGkZ/view?usp=drive_link"
	"https://drive.google.com/file/d/1O0WhQrleh1VziDN3xtVg-jGiC0Hdse5h/view?usp=drive_link"
	"https://drive.google.com/file/d/1IgO3rGDf_ZR0lf-PyN-YERe68SHX6PJu/view?usp=drive_link"
	"https://drive.google.com/file/d/177C6VLxtAhtHHYqzPKoccV1l2G-1QWVA/view?usp=drive_link"
	"https://drive.google.com/file/d/10vFF2VXil4y_cRqC2BQvph34ePQfqiqf/view?usp=drive_link"
	"https://drive.google.com/file/d/1jTsyNCiRLqT_FHR_9zQFe5sehqoYAyjv/view?usp=drive_link"
	"https://drive.google.com/file/d/1cMWH7s3eyoiAMtSSqtL5vJdDe0ExhNzG/view?usp=drive_link"
	"https://drive.google.com/file/d/1Sjj12RSBjFn_HqwBVk1PzerwDh4KyoRK/view?usp=drive_link"
	"https://drive.google.com/file/d/1qL1sFOlGjsZLMFwAW_jjFIb73G9h494H/view?usp=drive_link"
	"https://drive.google.com/file/d/1PMzVWvG7VMSwV5VnoFCfY_9bYTulzvfh/view?usp=drive_link"
	"https://drive.google.com/file/d/1A-sxj0EZvqHpWezdCkPQBsqcKDW4pJvc/view?usp=drive_link"
	"https://drive.google.com/file/d/1_6eXl4bJ1aUEhKNormxc4oYQ1fiyj-5x/view?usp=drive_link"
	"https://drive.google.com/file/d/1fsf300CLgHhozvoA8vjdWXaXtFLrUJAu/view?usp=drive_link"
	"https://drive.google.com/file/d/1pxfTvE3Y-CbziMVbUgruA_3O9PYgmCwU/view?usp=drive_link"
	"https://drive.google.com/file/d/1QdBlD3oNK4kceKbEr5T5EEaKMW9qgZWU/view?usp=drive_link"
	"https://drive.google.com/file/d/1ReI5IUWSYmb5TyiK0SxfKfbBjvfzqVVM/view?usp=drive_link"
	"https://drive.google.com/file/d/1qpherH_sK7-U_0CHZ7iuKgx3k196q-tQ/view?usp=drive_link"
)

failed=0 fetched=0 skipped=0
fetch() {  # fetch LINK [gdown options...]
	local link="$1"; shift
	if grep -qxF "$link" "$DONE_FILE"; then
		skipped=$((skipped + 1))
		return
	fi
	echo "Downloading $link"
	if gdown "$@" "$link" -c -O "$DEST/"; then
		echo "$link" >> "$DONE_FILE"
		fetched=$((fetched + 1))
	else
		echo "Failed to download $link" >&2
		failed=$((failed + 1))
	fi
}

for link in "${links_folders[@]}"; do fetch "$link" --folder; done
for link in "${links_archives[@]}"; do fetch "$link"; done

echo "Done downloading libraries: $fetched downloaded, $skipped already fetched earlier, $failed failed"
[ "$failed" -eq 0 ]
