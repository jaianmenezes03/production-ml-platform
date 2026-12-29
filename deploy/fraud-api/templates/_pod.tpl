{{/* The pod of the service. The Deployment and the Rollout have the same one. */}}
{{- define "fraud-api.pod" -}}
metadata:
  labels: { app: {{ .Release.Name }} }
  annotations:
    fraud-platform/keys-version: {{ .Values.keys.version | quote }}
spec:
  # Kubernetes would add FRAUD_API_PORT and others for the service, and the API refuses unknown settings.
  enableServiceLinks: false
  automountServiceAccountToken: false
  # The drain, plus the 6 seconds of docs/prediction-api.md, plus a margin for a busy machine.
  terminationGracePeriodSeconds: {{ add .Values.drainSeconds 15 }}
  securityContext:
    runAsNonRoot: true
    seccompProfile: { type: RuntimeDefault }
  containers:
    - name: api
      image: {{ .Values.image.repository }}@{{ .Values.image.digest }}
      ports:
        - { name: http, containerPort: 8000 }
      env:
        - name: FRAUD_API_KEYS
          valueFrom:
            secretKeyRef: { name: {{ .Values.keys.secret }}, key: keys }
        - { name: FRAUD_API_DRAIN_SECONDS, value: {{ .Values.drainSeconds | quote }} }
        {{- range $name, $value := .Values.settings }}
        - { name: FRAUD_API_{{ $name }}, value: {{ $value | quote }} }
        {{- end }}
      # The other two wait for the process to answer, which is before the model is loaded.
      startupProbe:
        httpGet: { path: /healthz, port: http }
        periodSeconds: 1
        timeoutSeconds: 2
        failureThreshold: 60
      readinessProbe:
        httpGet: { path: /readyz, port: http }
        periodSeconds: 2
        timeoutSeconds: 2
      livenessProbe:
        httpGet: { path: /healthz, port: http }
        periodSeconds: 10
        timeoutSeconds: 5
      resources: {{- toYaml .Values.resources | nindent 8 }}
      securityContext:
        allowPrivilegeEscalation: false
        readOnlyRootFilesystem: true
        capabilities: { drop: [ALL] }
{{- end }}
