{{/* Stable account keys and panel IDs are independent of subscriber numbers. */}}
{{- define "lab.accounts" -}}
{{- $accounts := dict -}}
{{- range $i := until (int .Values.ue.count) -}}
  {{- $key := printf "%c" (add 97 $i) -}}
  {{- $custom := default dict (index $.Values.accounts $key) -}}
  {{- $number := default (toString (add 10001 $i)) $custom.subscriber -}}
  {{- $port := add 5060 (mul 10 $i) -}}
  {{- $acct := dict "subscriber" $number "auth_username" $number "local_ip" "" "advertised_ip" "" "sip_port" $port "audio_port" (add $port 2) "adc_port" (add $port 4) "video_port" (add $port 6) -}}
  {{- $_ := set $accounts $key (mergeOverwrite $acct $custom) -}}
{{- end -}}
{{- toJson $accounts -}}
{{- end -}}
