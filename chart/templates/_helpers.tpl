{{- define "lab.workload" }}
---
apiVersion: apps/v1
kind: {{ ternary "StatefulSet" "Deployment" (hasKey . "claim") }}
metadata:
  name: {{ .name }}
  namespace: {{ default .root.Release.Namespace .namespace }}
  labels:
    app: {{ .name }}
spec:
  replicas: 1
  {{- if .claim }}
  serviceName: {{ .name }}
  {{- else if .rolling }}
  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxSurge: 1
      maxUnavailable: 0
  {{- else }}
  strategy:
    type: Recreate
  {{- end }}
  selector:
    matchLabels:
      app: {{ .name }}
  template:
    metadata:
      labels:
        app: {{ .name }}
        tier: {{ default .name .tier }}
      {{- if .revision }}
      annotations:
        lab-revision: {{ .revision | quote }}
      {{- end }}
    spec:
      automountServiceAccountToken: false
      {{- if .claim }}
      affinity:
        nodeAffinity:
          requiredDuringSchedulingIgnoredDuringExecution:
            nodeSelectorTerms:
              - matchExpressions:
                  - key: kubernetes.io/hostname
                    operator: In
                    values: [{{ .node | quote }}]
      {{- else if .node }}
      nodeSelector:
        kubernetes.io/hostname: {{ .node | quote }}
      {{- end }}
      containers:
        - name: app
          image: {{ .root.Values.image | quote }}
          command: [python, -u, /app/lab.py]
          env:
            - name: PYTHONDONTWRITEBYTECODE
              value: "1"
            {{- if .port }}
            - name: PORT
              value: {{ .port | quote }}
            {{- end }}
            {{- range $name, $value := .env }}
            - name: {{ $name }}
              value: {{ $value | quote }}
            {{- end }}
            {{- if .config }}
            - name: UPSTREAM
              valueFrom:
                configMapKeyRef:
                  name: settings
                  key: upstream
            {{- end }}
          {{- if .port }}
          ports:
            - name: http
              containerPort: {{ .port }}
          readinessProbe:
            httpGet:
              path: {{ default "/healthz" .readiness | quote }}
              port: http
            periodSeconds: 2
          {{- if .liveness }}
          livenessProbe:
            httpGet:
              path: /healthz
              port: http
            periodSeconds: 2
            failureThreshold: 3
          {{- if .startup }}
          startupProbe:
            httpGet:
              path: /healthz
              port: http
            periodSeconds: 2
            failureThreshold: 20
          {{- end }}
          {{- end }}
          {{- end }}
          volumeMounts:
            - {name: code, mountPath: /app, readOnly: true}
            {{- if .claim }}
            - {name: data, mountPath: /data}
            {{- end }}
      volumes:
        - name: code
          configMap:
            name: lab-app
        {{- if .claim }}
        - name: data
          persistentVolumeClaim:
            claimName: {{ .claim }}
        {{- end }}
{{- end }}

{{- define "lab.service" }}
---
apiVersion: v1
kind: Service
metadata:
  name: {{ .name }}
  namespace: {{ default .root.Release.Namespace .namespace }}
  labels:
    app: {{ .name }}
spec:
  {{- if .headless }}
  clusterIP: None
  {{- end }}
  {{- if .local }}
  internalTrafficPolicy: Local
  {{- end }}
  selector:
    tier: {{ default .name .tier }}
  ports:
    - name: http
      port: {{ default 80 .port }}
      targetPort: {{ .target }}
{{- end }}

{{- define "lab.code" }}
---
apiVersion: v1
kind: ConfigMap
metadata:
  name: lab-app
  namespace: {{ default .root.Release.Namespace .namespace }}
data:
  lab.py: |
{{ .root.Files.Get "app/lab.py" | indent 4 }}
{{- end }}
