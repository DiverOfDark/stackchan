{{/*
Expand the name of the chart.
*/}}
{{- define "voice-assistant.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/*
Create a default fully qualified app name.
*/}}
{{- define "voice-assistant.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/*
Common labels.
*/}}
{{- define "voice-assistant.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
app.kubernetes.io/name: {{ include "voice-assistant.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{/*
Selector labels.
*/}}
{{- define "voice-assistant.selectorLabels" -}}
app.kubernetes.io/name: {{ include "voice-assistant.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{/*
Name of the K8s Secret that holds the Anthropic API key.
*/}}
{{- define "voice-assistant.anthropicSecretName" -}}
{{- default (printf "%s-anthropic" (include "voice-assistant.fullname" .)) .Values.anthropic.apiKey.existingSecret -}}
{{- end -}}

{{/*
Name of the K8s Secret that holds the OpenAI API key.
*/}}
{{- define "voice-assistant.openaiSecretName" -}}
{{- default (printf "%s-openai" (include "voice-assistant.fullname" .)) .Values.openai.apiKey.existingSecret -}}
{{- end -}}

{{/*
TLS secret name for the Ingress.
*/}}
{{- define "voice-assistant.ingressTlsSecretName" -}}
{{- default (printf "%s-tls" (include "voice-assistant.fullname" .)) .Values.ingress.tls.secretName -}}
{{- end -}}
