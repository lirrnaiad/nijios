# >>> NijiOS prompt >>>
# user@host in your AtCoder rank color. Put your rank in ~/.niji-rank
# (gray brown green cyan blue yellow orange red), e.g.: echo green > ~/.niji-rank
NIJI_RANK=$(cat ~/.niji-rank 2>/dev/null); export NIJI_RANK=${NIJI_RANK:-gray}
case $NIJI_RANK in
  gray) c=90;; brown) c=33;; green) c=32;; cyan) c=36;;
  blue) c=34;; yellow) c=93;; orange) c=91;; red) c=31;; *) c=37;;
esac
PS1="\[\e[1;${c}m\]\u@\h\[\e[0m\]:\[\e[1;34m\]\w\[\e[0m\]\\$ "
unset c
# Show fastfetch once per console login (not inside tmux panes)
if [ -t 1 ] && [ -z "$TMUX" ] && command -v fastfetch >/dev/null 2>&1; then
  fastfetch
fi
# <<< NijiOS prompt <<<

