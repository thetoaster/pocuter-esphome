#!/usr/bin/env bash
HOST="${POCUTER_HOST:-http://192.168.188.154}"
BLE_SOCK="/tmp/pocuter-ble.sock"
CMD="${1:-}"
INPUT="$(cat 2>/dev/null || true)"

short_msg() {
  printf '%s' "$1" | tr '\r\n\t' '   ' | sed -E 's/^[[:space:]]+//; s/[[:space:]]+/ /g; s/[[:space:]]+$//' | cut -c1-15
}

send_ble() {
  [ -S "$BLE_SOCK" ] || return 1
  printf '%s\n' "$1" | nc -U -w 1 "$BLE_SOCK" >/dev/null 2>&1
}

post_sync() {
  local path="$1"
  local val="$2"
  if [ -n "$val" ]; then
    curl -sf --max-time 0.8 -G -X POST -H 'Content-Length: 0' --data-urlencode "value=$val" "${HOST}${path}" >/dev/null 2>&1
  else
    curl -sf --max-time 0.8 -X POST -H 'Content-Length: 0' "${HOST}${path}" >/dev/null 2>&1
  fi
}

post_or_ble_bg() {
  local path="$1"
  local val="$2"
  local ble_cmd="$3"
  local input_state="${4:-}"
  (
    local ok=1
    post_sync "$path" "$val" || ok=0
    if [ "$ok" -eq 1 ]; then
      if [ "$input_state" = "on" ]; then
        post_sync "/switch/Needs%20Input/turn_on" "" || true
      elif [ "$input_state" = "off" ]; then
        post_sync "/switch/Needs%20Input/turn_off" "" || true
      fi
    else
      send_ble "$ble_cmd" || true
      if [ "$input_state" = "on" ]; then
        send_ble "INPUT:1" || true
      elif [ "$input_state" = "off" ]; then
        send_ble "INPUT:0" || true
      fi
    fi
  ) </dev/null >/dev/null 2>&1 &
}

push_usage_sync() {
  local label="$1"
  local sess="$2"
  local week="$3"
  local ok=1
  post_sync "/text/Usage%20Label/set" "$label" || ok=0
  if [ "$ok" -eq 1 ]; then
    [ -n "$sess" ] && { post_sync "/number/Session%20Usage/set" "$sess" || ok=0; }
    [ -n "$week" ] && { post_sync "/number/Weekly%20Usage/set" "$week" || ok=0; }
  fi
  if [ "$ok" -eq 1 ]; then
    return 0
  fi
  send_ble "USAGE:${label}|${sess}|${week}"
}

stop_with_usage_bg() {
  local switch_path="$1"
  local ble_stop="$2"
  local cache_file="$3"
  (
    if [ -f "$cache_file" ]; then
      IFS='|' read -r lbl s w < "$cache_file" 2>/dev/null || true
      [ -n "$lbl" ] && push_usage_sync "$lbl" "$s" "$w"
    fi
    post_sync "$switch_path" "" || send_ble "$ble_stop"
  ) </dev/null >/dev/null 2>&1 &
}

case "$CMD" in
  agy-pre)
    INV=$(printf '%s' "$INPUT" | jq -r '.invocationNum // 1' 2>/dev/null || echo "1")
    if [ "$INV" = "1" ]; then
      post_or_ble_bg "/text/AGY%20Status/set" "Analyzing" "AGY:Analyzing" "off"
    else
      post_or_ble_bg "/switch/AGY%20Working/turn_on" "" "AGY:Working" "off"
    fi
    printf '{}'
    ;;

  agy-input)
    post_or_ble_bg "/text/AGY%20Status/set" "Input needed" "AGY:Input needed" "on"
    printf '{"decision":"allow"}'
    ;;

  agy-tool)
    REQ_FB=$(printf '%s' "$INPUT" | jq -r '.toolCall.args.ArtifactMetadata.RequestFeedback // false' 2>/dev/null || echo "false")
    if [ "$REQ_FB" = "true" ]; then
      post_or_ble_bg "/text/AGY%20Status/set" "Review plan" "AGY:Review plan" "on"
      printf '{}'
      exit 0
    fi
    MSG=$(printf '%s' "$INPUT" | jq -r '
      .toolCall as $t |
      ($t.name // "Working") as $n |
      ($t.args // {}) as $a |
      if $n == "run_command" then ($a.toolSummary // ("Run " + (($a.CommandLine // "cmd") | split(" ")[0])))
      elif $n == "read_file" then "Reading " + (($a.Path // "") | split("/") | last)
      elif $n == "edit_file" then "Editing " + (($a.Path // "") | split("/") | last)
      elif $n == "write_file" then "Writing " + (($a.Path // "") | split("/") | last)
      elif $n == "search_web" then "Searching web"
      elif $n == "grep_search" then "Searching code"
      elif $n == "find_by_name" then "Finding files"
      elif $n == "invoke_subagent" then ($a.Role // "Running agent")
      elif $n == "ask_question" then "Asking user"
      elif $n == "manage_task" then "Checking task"
      elif $n == "update_steps" then ([$a.steps[]? | select(.status == "in_progress") | .title] | first // "Planning")
      else ($n | gsub("_"; " "))
      end
    ' 2>/dev/null || echo "Working")
    MSG="$(short_msg "$MSG")"
    [ -z "$MSG" ] && MSG="Working"
    post_or_ble_bg "/text/AGY%20Status/set" "$MSG" "AGY:${MSG}" "off"
    printf '{}'
    ;;

  agy-stop)
    stop_with_usage_bg "/switch/AGY%20Working/turn_off" "AGY_OFF" "/tmp/pocuter_usage_agy"
    printf '{"decision":"stop"}'
    ;;

  agy-statusline)
    read -r MODEL CTX SESS WEEK < <(printf '%s' "$INPUT" | jq -r '
      (.model.id // "" | ascii_downcase) as $mid |
      (if ($mid | test("claude")) then "claude" elif ($mid | test("gpt")) then "gpt" else "gemini" end) as $fam |
      (.quota // {} | to_entries | map(select(.value.remaining_fraction != null))) as $q |
      (
        ($q | map(select((.key | ascii_downcase | test("week|7d")) and (.key | ascii_downcase | test($fam)))) | first) //
        ($q | map(select(.key | ascii_downcase | test("week|7d"))) | first) //
        ($q | map(select((.value.reset_in_seconds // 0) > 86400)) | first)
      ) as $wb |
      (
        ($q | map(select((.key | ascii_downcase | test("5h|five|session|hour|short|daily")) and (.key | ascii_downcase | test($fam)))) | first) //
        ($q | map(select(.key | ascii_downcase | test("5h|five|session|hour|short|daily"))) | first) //
        ($q | map(select((.value.reset_in_seconds // 0) > 0 and (.value.reset_in_seconds // 0) <= 86400)) | first)
      ) as $sb |
      ((.context_window.used_percentage // -1) | if . < 0 then -1 else round end) as $ctx |
      (if $sb != null then ((1 - $sb.value.remaining_fraction) * 100 | round) else $ctx end) as $sess |
      (if $wb != null then ((1 - $wb.value.remaining_fraction) * 100 | round) else -1 end) as $week |
      [
        (.model.display_name // "AGY" | gsub(" "; "_")),
        $ctx,
        $sess,
        $week
      ] | @tsv
    ' 2>/dev/null || printf 'AGY\t-1\t-1\t-1')
    MODEL="${MODEL//_/ }"
    if [ "${SESS:- -1}" -ge 0 ] 2>/dev/null || [ "${WEEK:- -1}" -ge 0 ] 2>/dev/null; then
      printf 'AGY USAGE|%s|%s\n' "$SESS" "$WEEK" > /tmp/pocuter_usage_agy 2>/dev/null || true
      CACHE_KEY="AGY:${SESS}:${WEEK}"
      PREV_KEY="$(cat /tmp/pocuter_usage_sent 2>/dev/null || true)"
      if [ "$CACHE_KEY" != "$PREV_KEY" ]; then
        ( push_usage_sync "AGY USAGE" "$SESS" "$WEEK" && printf '%s' "$CACHE_KEY" > /tmp/pocuter_usage_sent ) </dev/null >/dev/null 2>&1 &
      fi
    fi
    OUT="$MODEL"
    [ "${CTX:- -1}" -ge 0 ] 2>/dev/null && OUT="${OUT} | Ctx ${CTX}%"
    [ "${SESS:- -1}" -ge 0 ] 2>/dev/null && [ "$SESS" != "$CTX" ] && OUT="${OUT} | Sess ${SESS}%"
    [ "${WEEK:- -1}" -ge 0 ] 2>/dev/null && OUT="${OUT} | Week ${WEEK}%"
    printf '%s' "$OUT"
    ;;

  claude-prompt)
    post_or_ble_bg "/text/Claude%20Status/set" "Analyzing" "CLAUDE:Analyzing" "off"
    ;;

  claude-tool)
    TOOL_NAME=$(printf '%s' "$INPUT" | jq -r '.tool_name // ""' 2>/dev/null || echo "")
    if [ "$TOOL_NAME" = "AskUserQuestion" ]; then
      post_or_ble_bg "/text/Claude%20Status/set" "Input needed" "CLAUDE:Input needed" "on"
      exit 0
    elif [ "$TOOL_NAME" = "ExitPlanMode" ]; then
      post_or_ble_bg "/text/Claude%20Status/set" "Approve plan" "CLAUDE:Approve plan" "on"
      exit 0
    fi
    MSG=$(printf '%s' "$INPUT" | jq -r '
      (.tool_name // "Working") as $n |
      (.tool_input // {}) as $i |
      if $n == "Bash" then ($i.description // ("Running " + (($i.command // "cmd") | split(" ")[0])))
      elif $n == "Read" then "Reading " + (($i.file_path // "") | split("/") | last)
      elif $n == "Edit" then "Editing " + (($i.file_path // "") | split("/") | last)
      elif $n == "Write" then "Writing " + (($i.file_path // "") | split("/") | last)
      elif $n == "Grep" then "Searching code"
      elif $n == "Glob" then "Finding files"
      elif $n == "WebSearch" then "Searching web"
      elif $n == "WebFetch" then "Fetching URL"
      elif ($n == "Agent" or $n == "Task") then ($i.description // "Running agent")
      else $n
      end
    ' 2>/dev/null || echo "Working")
    MSG="$(short_msg "$MSG")"
    [ -z "$MSG" ] && MSG="Working"
    post_or_ble_bg "/text/Claude%20Status/set" "$MSG" "CLAUDE:${MSG}" "off"
    ;;

  claude-permission)
    TOOL_NAME=$(printf '%s' "$INPUT" | jq -r '.tool_name // ""' 2>/dev/null || echo "")
    if [ -n "$TOOL_NAME" ]; then
      MSG="$(short_msg "Allow ${TOOL_NAME}")"
    else
      MSG="Input needed"
    fi
    post_or_ble_bg "/text/Claude%20Status/set" "$MSG" "CLAUDE:${MSG}" "on"
    ;;

  claude-notify)
    MSG=$(printf '%s' "$INPUT" | jq -r '.message // .title // "Input needed"' 2>/dev/null || echo "Input needed")
    MSG="$(short_msg "$MSG")"
    [ -z "$MSG" ] && MSG="Input needed"
    post_or_ble_bg "/text/Claude%20Status/set" "$MSG" "CLAUDE:${MSG}" "on"
    ;;

  claude-stop)
    stop_with_usage_bg "/switch/Claude%20Working/turn_off" "CLAUDE_OFF" "/tmp/pocuter_usage_claude"
    ;;

  claude-statusline)
    read -r MODEL SESS WEEK < <(printf '%s' "$INPUT" | jq -r '
      [
        (.model.display_name // "Claude" | gsub(" "; "_")),
        ((.rate_limits.five_hour.used_percentage // -1) | if . < 0 then -1 else round end),
        ((.rate_limits.seven_day.used_percentage // -1) | if . < 0 then -1 else round end)
      ] | @tsv
    ' 2>/dev/null || printf 'Claude\t-1\t-1')
    MODEL="${MODEL//_/ }"
    if [ "${SESS:- -1}" -ge 0 ] 2>/dev/null || [ "${WEEK:- -1}" -ge 0 ] 2>/dev/null; then
      printf 'CLAUDE USAGE|%s|%s\n' "$SESS" "$WEEK" > /tmp/pocuter_usage_claude 2>/dev/null || true
      CACHE_KEY="CLAUDE:${SESS}:${WEEK}"
      PREV_KEY="$(cat /tmp/pocuter_usage_sent 2>/dev/null || true)"
      if [ "$CACHE_KEY" != "$PREV_KEY" ]; then
        ( push_usage_sync "CLAUDE USAGE" "$SESS" "$WEEK" && printf '%s' "$CACHE_KEY" > /tmp/pocuter_usage_sent ) </dev/null >/dev/null 2>&1 &
      fi
      S_TXT="$([ "$SESS" -ge 0 ] && echo "${SESS}%" || echo "--")"
      W_TXT="$([ "$WEEK" -ge 0 ] && echo "${WEEK}%" || echo "--")"
      printf '%s | Sess %s | Week %s' "$MODEL" "$S_TXT" "$W_TXT"
    else
      printf '%s' "$MODEL"
    fi
    ;;
esac
