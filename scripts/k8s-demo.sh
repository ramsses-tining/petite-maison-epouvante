#!/usr/bin/env bash
# Déploie et ouvre le laboratoire Kubernetes PME en une commande.
# Le cluster est multi-nœuds K3d dans un seul hôte Docker/Codespaces.
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

CLUSTER_NAME="pme-demo"
DEFAULT_CONTEXT="k3d-$CLUSTER_NAME"
NAMESPACE="pme-demo"
K3D_VERSION="v5.9.0"
K3D_SERVERS=3
K3D_AGENTS="${PME_K3D_AGENTS:-3}"
K3S_IMAGE="rancher/k3s:v1.36.7-k3s1"
KUBECTL_VERSION="v1.36.7"
API_IMAGE="petite-maison-epouvante-api:0.1.0"
FRONTEND_IMAGE="petite-maison-epouvante-frontend:0.1.0"
EDGE_LOCAL_PORT="${PME_EDGE_PORT:-18765}"

if [[ ! "$EDGE_LOCAL_PORT" =~ ^[1-9][0-9]{3,4}$ ]] || (( EDGE_LOCAL_PORT < 1024 || EDGE_LOCAL_PORT > 65535 )); then
  echo "PME_EDGE_PORT doit être un port TCP entre 1024 et 65535 (valeur reçue : $EDGE_LOCAL_PORT)." >&2
  exit 2
fi

if [[ ! "$K3D_AGENTS" =~ ^[1-9][0-9]*$ ]]; then
  echo "PME_K3D_AGENTS doit être un entier positif (valeur reçue : $K3D_AGENTS)." >&2
  exit 2
fi

LOCAL_ROOT="$ROOT_DIR/.local/k8s-demo"
TOOL_BIN="$ROOT_DIR/.local/bin"
PID_DIR="$LOCAL_ROOT/pids"
LOG_DIR="$LOCAL_ROOT/logs"
KUBECTL_BIN="$TOOL_BIN/kubectl"
K3D_BIN="$TOOL_BIN/k3d"

ACTION="up"
if [[ $# -gt 0 ]]; then
  ACTION="$1"
  shift
fi
if [[ $# -gt 0 ]]; then
  echo "Argument inattendu : $*" >&2
  exit 2
fi

usage() {
  cat <<'HELP'
Laboratoire Kubernetes PME — un seul cluster K3d multi-nœuds

  bash scripts/k8s-demo.sh          Crée/réutilise pme-demo, déploie et ouvre les interfaces
  bash scripts/k8s-demo.sh status   Affiche le control plane, les workers et les Pods
  bash scripts/k8s-demo.sh stop     Arrête les port-forward et le cluster sans supprimer les données
  bash scripts/k8s-demo.sh help     Affiche cette aide

Topologie Codespaces par défaut : 3 serveurs K3s/etcd et 3 agents.
Entrée navigateur Traefik : port privé ${PME_EDGE_PORT:-18765} (modifiable via PME_EDGE_PORT).
Pour la CI à ressources limitées, PME_K3D_AGENTS peut réduire le nombre d’agents.

Un autre contexte local peut être choisi avec PME_KUBE_CONTEXT, à condition
que ses nœuds de travail portent le label pme.io/role=worker.
Sans PME_KUBE_CONTEXT, le script utilise uniquement le cluster k3d nommé pme-demo.
Aucun cluster distant, serveur cloud ou service payant n’est utilisé.
HELP
}

log() {
  printf '\n[%s] %s\n' "$(date '+%H:%M:%S')" "$*"
}

die() {
  echo "ERREUR : $*" >&2
  exit 1
}

is_local_context() {
  case "$1" in
    kind-*|k3d-*|minikube) return 0 ;;
    *) return 1 ;;
  esac
}

if [[ "$ACTION" == "help" || "$ACTION" == "--help" || "$ACTION" == "-h" ]]; then
  usage
  exit 0
fi

REQUESTED_CONTEXT="${PME_KUBE_CONTEXT-}"
TARGET_CONTEXT="$DEFAULT_CONTEXT"
CUSTOM_CONTEXT="false"

if [[ -n "$REQUESTED_CONTEXT" ]]; then
  if ! is_local_context "$REQUESTED_CONTEXT"; then
    die "Contexte Kubernetes refusé : $REQUESTED_CONTEXT. Seuls kind-*, k3d-* et minikube sont autorisés."
  fi
  TARGET_CONTEXT="$REQUESTED_CONTEXT"
  CUSTOM_CONTEXT="true"
fi

case "$ACTION" in
  up|status|stop) ;;
  *) usage; die "Action inconnue : $ACTION" ;;
esac

mkdir -p "$TOOL_BIN" "$PID_DIR" "$LOG_DIR"
chmod 700 "$LOCAL_ROOT" "$PID_DIR" "$LOG_DIR"

ensure_linux() {
  [[ "$(uname -s)" == "Linux" ]] || die "Ce script est prévu pour le Linux du Codespace. Lance-le depuis le terminal du Codespace."
}

ensure_kubectl() {
  ensure_linux
  command -v curl >/dev/null 2>&1 || die "curl est requis."
  command -v sha256sum >/dev/null 2>&1 || die "sha256sum est requis."
  command -v python3 >/dev/null 2>&1 || die "python3 est requis."

  if [[ -x "$KUBECTL_BIN" ]] && "$KUBECTL_BIN" version --client 2>/dev/null | grep -Fq "$KUBECTL_VERSION"; then
    return
  fi

  local arch tmp expected
  case "$(uname -m)" in
    x86_64) arch="amd64" ;;
    aarch64|arm64) arch="arm64" ;;
    *) die "Architecture Linux non prise en charge : $(uname -m)." ;;
  esac

  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' RETURN
  log "Installation locale de kubectl $KUBECTL_VERSION (vérification SHA-256 officielle)"
  curl --fail --location --retry 3 --retry-delay 2 "https://dl.k8s.io/release/$KUBECTL_VERSION/bin/linux/$arch/kubectl" --output "$tmp/kubectl"
  curl --fail --location --retry 3 --retry-delay 2 "https://dl.k8s.io/release/$KUBECTL_VERSION/bin/linux/$arch/kubectl.sha256" --output "$tmp/kubectl.sha256"
  expected="$(tr -d '[:space:]' < "$tmp/kubectl.sha256")"
  [[ "$expected" =~ ^[0-9a-f]{64}$ ]] || die "Le checksum officiel de kubectl a un format invalide."
  printf '%s  %s\n' "$expected" "$tmp/kubectl" | sha256sum --check --status || die "Checksum SHA-256 kubectl invalide."
  install -m 0755 "$tmp/kubectl" "$KUBECTL_BIN"
  rm -rf "$tmp"
  trap - RETURN
}

ensure_k3d() {
  ensure_linux
  command -v curl >/dev/null 2>&1 || die "curl est requis."
  command -v sha256sum >/dev/null 2>&1 || die "sha256sum est requis."

  local arch asset tmp expected
  case "$(uname -m)" in
    x86_64) arch="amd64" ;;
    aarch64|arm64) arch="arm64" ;;
    *) die "Architecture Linux non prise en charge pour k3d : $(uname -m)." ;;
  esac
  asset="k3d-linux-$arch"

  if [[ -x "$K3D_BIN" ]] && "$K3D_BIN" version 2>/dev/null | grep -Fq "$K3D_VERSION"; then
    return
  fi

  tmp="$(mktemp -d)"
  log "Installation locale de k3d $K3D_VERSION (binaire contrôlé par SHA-256)"
  local release_url="https://github.com/k3d-io/k3d/releases/download/$K3D_VERSION"
  curl --fail --location --retry 3 --retry-delay 2 "$release_url/$asset" --output "$tmp/$asset"
  curl --fail --location --retry 3 --retry-delay 2 "$release_url/checksums.txt" --output "$tmp/checksums.txt"
  expected="$(awk -v asset="$asset" '$2 == asset || $2 == "_dist/" asset { print $1 }' "$tmp/checksums.txt")"
  [[ "$expected" =~ ^[0-9a-f]{64}$ ]] || die "Checksum SHA-256 officiel introuvable pour $asset."
  printf '%s  %s\n' "$expected" "$tmp/$asset" | sha256sum --check --status || die "Checksum SHA-256 k3d invalide."
  install -m 0755 "$tmp/$asset" "$K3D_BIN"
  rm -rf "$tmp"
}

kube() {
  "$KUBECTL_BIN" --context "$TARGET_CONTEXT" "$@"
}

verify_local_cluster_shape() {
  local node_names="" actual_count=0 expected_count missing="" index node attempt
  local query_error="" observed_nodes=""
  expected_count="$((K3D_SERVERS + K3D_AGENTS))"

  # Just after "k3d cluster create", the API server can be reachable before
  # every K3s node has registered its Kubernetes Node object. Do not mistake
  # that short registration window for an old SQLite/single-server cluster.
  log "Attente de l'enregistrement des $expected_count nœuds K3d attendus"
  for attempt in {1..20}; do
    if observed_nodes="$(kube get nodes -o name --request-timeout=5s 2>&1)"; then
      node_names="$observed_nodes"
      query_error=""
    else
      node_names=""
      query_error="$observed_nodes"
    fi

    actual_count="$(awk 'NF { count += 1 } END { print count + 0 }' <<< "$node_names")"
    missing=""

    for ((index = 0; index < K3D_SERVERS; index++)); do
      node="node/k3d-${CLUSTER_NAME}-server-${index}"
      if ! grep -Fxq "$node" <<< "$node_names"; then
        missing="${missing}${node#node/} "
      fi
    done
    for ((index = 0; index < K3D_AGENTS; index++)); do
      node="node/k3d-${CLUSTER_NAME}-agent-${index}"
      if ! grep -Fxq "$node" <<< "$node_names"; then
        missing="${missing}${node#node/} "
      fi
    done

    if [[ -z "$missing" && "$actual_count" -eq "$expected_count" ]]; then
      log "Les $expected_count nœuds K3d attendus sont enregistrés dans Kubernetes."
      return 0
    fi

    if [[ "$attempt" -lt 20 ]]; then
      sleep 2
    fi
  done

  die "Le cluster K3d pme-demo n'a pas atteint la topologie attendue après la fenêtre d'attente (3 serveurs + $K3D_AGENTS agents ; $actual_count nœuds observés). Nœuds manquants : ${missing:-aucun}. ${query_error:+Dernière erreur kubectl : $query_error} Aucune ressource ni aucun volume n'a été supprimé. Si le cluster est un ancien cluster mono-serveur SQLite, il ne peut pas être converti en etcd HA ; vérifier et sauvegarder ses données avant toute décision de recréation."
}
label_local_cluster_nodes() {
  local index zone node
  for ((index = 0; index < K3D_SERVERS; index++)); do
    node="k3d-${CLUSTER_NAME}-server-${index}"
    zone="lab-zone-$((index + 1))"
    kube label node "$node" \
      pme.io/role=control-plane \
      topology.kubernetes.io/zone="$zone" --overwrite
  done

  for ((index = 0; index < K3D_AGENTS; index++)); do
    node="k3d-${CLUSTER_NAME}-agent-${index}"
    zone="lab-zone-$((index % 3 + 1))"
    kube label node "$node" \
      pme.io/role=worker \
      topology.kubernetes.io/zone="$zone" --overwrite
  done
}

validate_lab_topology() {
  PATH="$TOOL_BIN:$PATH" python3 "$ROOT_DIR/scripts/check_k3d_lab_topology.py" \
    --context "$TARGET_CONTEXT" \
    --expected-servers "$K3D_SERVERS" \
    --expected-agents "$K3D_AGENTS" "$@"
}

verify_custom_worker_nodes() {
  local workers
  workers="$(kube get nodes -l pme.io/role=worker -o name)"
  [[ -n "$workers" ]] || die "Le contexte local personnalisé doit avoir au moins un nœud portant pme.io/role=worker avant d'utiliser l'overlay de démonstration."
}

cluster_exists() {
  "$K3D_BIN" cluster list 2>/dev/null | awk -v cluster="$CLUSTER_NAME" '$1 == cluster { found=1 } END { exit !found }'
}

ensure_cluster() {
  ensure_k3d
  command -v docker >/dev/null 2>&1 || die "Docker CLI introuvable dans ce Codespace."
  docker info >/dev/null 2>&1 || die "Le moteur Docker n'est pas disponible. Vérifie que le Codespace a bien son moteur Docker."

  if cluster_exists; then
    log "Réutilisation du cluster K3d unique $CLUSTER_NAME"
    "$K3D_BIN" cluster start "$CLUSTER_NAME"
  else
    log "Création du cluster K3d $CLUSTER_NAME : $K3D_SERVERS serveurs etcd + $K3D_AGENTS agents"
    "$K3D_BIN" cluster create "$CLUSTER_NAME" \
      --image "$K3S_IMAGE" \
      --servers "$K3D_SERVERS" \
      --agents "$K3D_AGENTS" \
      --subnet auto \
      --wait --timeout 600s \
      --kubeconfig-update-default --kubeconfig-switch-context=false
  fi

  "$K3D_BIN" kubeconfig merge "$CLUSTER_NAME" --kubeconfig-merge-default --kubeconfig-switch-context=false >/dev/null
  kube config get-contexts -o name | grep -Fxq "$TARGET_CONTEXT" || die "Le contexte $TARGET_CONTEXT n'a pas été créé dans kubeconfig."

  verify_local_cluster_shape
  label_local_cluster_nodes
  validate_lab_topology
}

check_selected_context() {
  if [[ "$CUSTOM_CONTEXT" == "true" ]]; then
    ensure_kubectl
    kube config get-contexts -o name | grep -Fxq "$TARGET_CONTEXT" || die "Le contexte local $TARGET_CONTEXT n'existe pas dans kubeconfig."
  fi
}

stop_one_forward() {
  local name="$1" pid_file pid command_line
  pid_file="$PID_DIR/$name.pid"
  [[ -f "$pid_file" ]] || return 0
  pid="$(cat "$pid_file" 2>/dev/null || true)"

  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    command_line="$(ps -p "$pid" -o args= 2>/dev/null || true)"
    if [[ "$command_line" == *"port-forward"* ]]; then
      kill "$pid" 2>/dev/null || true
      for _ in {1..5}; do
        kill -0 "$pid" 2>/dev/null || break
        sleep 1
      done
      kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
    fi
  fi
  rm -f "$pid_file"
}

stop_forwards() {
  for name in edge frontend keycloak api grafana prometheus; do
    stop_one_forward "$name"
  done
}

show_diagnostics() {
  echo
  echo "État des nœuds :"
  kube get nodes -o wide 2>/dev/null || true

  echo
  echo "URL OIDC publique configurée (aucun secret affiché) :"
  kube -n "$NAMESPACE" get configmap pme-public-urls \
    -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}' 2>/dev/null || true
  echo

  echo
  echo "État des Pods et des Jobs dans $NAMESPACE :"
  kube -n "$NAMESPACE" get pods -o wide 2>/dev/null || true
  kube -n "$NAMESPACE" get jobs 2>/dev/null || true

  echo
  echo "Derniers événements Kubernetes :"
  kube -n "$NAMESPACE" get events --sort-by=.lastTimestamp 2>/dev/null | tail -n 30 || true

  echo
  echo "Journaux ciblés (frontend, Keycloak, API, Prometheus, Traefik) :"
  kube -n "$NAMESPACE" logs deployment/frontend --all-containers=true --tail=80 2>/dev/null || true
  kube -n "$NAMESPACE" logs statefulset/keycloak --all-containers=true --tail=40 2>/dev/null || true
  kube -n "$NAMESPACE" logs deployment/api --all-containers=true --tail=40 2>/dev/null || true
  kube -n "$NAMESPACE" logs deployment/prometheus --all-containers=true --tail=40 2>/dev/null || true
  kube -n kube-system logs deployment/traefik --all-containers=true --tail=40 2>/dev/null || true

  echo
  echo "Journaux des port-forward locaux :"
  local forward_log
  for forward_log in edge keycloak api prometheus grafana; do
    if [[ -f "$LOG_DIR/$forward_log.log" ]]; then
      echo "--- $forward_log ---"
      tail -n 20 "$LOG_DIR/$forward_log.log" 2>/dev/null || true
    fi
  done

  if [[ "$TARGET_CONTEXT" == "$DEFAULT_CONTEXT" ]] && command -v docker >/dev/null 2>&1; then
    echo
    echo "Vérification containerd sur les nœuds K3d :"
    local node
    while IFS= read -r node; do
      if docker exec "$node" /bin/ctr \
        --address /run/k3s/containerd/containerd.sock version 2>&1; then
        echo "containerd OK : $node"
      else
        echo "containerd indisponible : $node"
      fi
    done < <(k3d_expected_nodes)
  fi
}

start_port_forward() {
  local name="$1" service="$2" local_port="$3" target_port="$4" namespace="${5:-$NAMESPACE}" pid_file log_file bind_address pid command_line
  pid_file="$PID_DIR/$name.pid"
  log_file="$LOG_DIR/$name.log"

  stop_one_forward "$name"

  if python3 - "$local_port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
  then
    die "Le port local $local_port est déjà utilisé. Arrête le service qui l'occupe, puis relance le script."
  fi

  bind_address="127.0.0.1"
  if [[ -n "${CODESPACE_NAME-}" ]]; then
    bind_address="0.0.0.0"
  fi

  log "Ouverture du port-forward $service : $local_port -> $target_port"
  nohup "$KUBECTL_BIN" --context "$TARGET_CONTEXT" -n "$namespace" port-forward --address "$bind_address" "svc/$service" "$local_port:$target_port" > "$log_file" 2>&1 < /dev/null &
  pid="$!"
  printf '%s\n' "$pid" > "$pid_file"

  for _ in {1..20}; do
    if ! kill -0 "$pid" 2>/dev/null; then
      cat "$log_file" >&2 || true
      die "Le port-forward $service s'est arrêté prématurément."
    fi
    if python3 - "$local_port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
    then
      return 0
    fi
    sleep 1
  done

  cat "$log_file" >&2 || true
  die "Le port $local_port n'est pas devenu disponible pour $service."
}

wait_for_traefik_addon() {
  local attempt found="false"
  log "Attente de l'installation de l'add-on Traefik par K3s (maximum 5 minutes)"
  for attempt in {1..100}; do
    if kube -n kube-system get deployment traefik >/dev/null 2>&1; then
      found="true"
      break
    fi
    sleep 3
  done

  [[ "$found" == "true" ]] || {
    kube -n kube-system get pods -o wide >&2 || true
    die "Le Deployment Traefik fourni par K3s n'est pas apparu dans kube-system après 5 minutes."
  }

  kube -n kube-system rollout status deployment/traefik --timeout=300s
  kube wait --for=condition=Established crd/middlewares.traefik.io --timeout=120s
  log "Traefik est prêt et ses CRD Middleware sont établies."
}

wait_http() {
  local url="$1"
  for _ in {1..40}; do
    if curl --connect-timeout 3 --max-time 8 --fail --silent "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  die "Le service ne répond pas sur $url."
}

k3d_expected_nodes() {
  local index
  for ((index = 0; index < K3D_SERVERS; index++)); do
    printf 'k3d-%s-server-%s\n' "$CLUSTER_NAME" "$index"
  done
  for ((index = 0; index < K3D_AGENTS; index++)); do
    printf 'k3d-%s-agent-%s\n' "$CLUSTER_NAME" "$index"
  done
}

wait_for_k3d_containerd() {
  local attempt node all_ready
  log "Vérification de containerd sur les $((K3D_SERVERS + K3D_AGENTS)) nœuds K3d"
  for attempt in {1..30}; do
    all_ready="true"
    while IFS= read -r node; do
      if ! docker exec "$node" /bin/ctr \
        --address /run/k3s/containerd/containerd.sock version >/dev/null 2>&1; then
        all_ready="false"
        break
      fi
    done < <(k3d_expected_nodes)

    if [[ "$all_ready" == "true" ]]; then
      log "Containerd répond sur tous les nœuds K3d."
      return 0
    fi
    sleep 2
  done

  echo "ERREUR : containerd ne répond pas sur tous les nœuds après 60 secondes." >&2
  while IFS= read -r node; do
    if docker inspect "$node" >/dev/null 2>&1; then
      docker exec "$node" sh -c 'ps | grep "[c]ontainerd" || true' >&2 || true
    else
      echo "Nœud Docker absent : $node" >&2
    fi
  done < <(k3d_expected_nodes)
  return 1
}

verify_k3d_images_on_all_nodes() {
  local node images image
  while IFS= read -r node; do
    images="$(docker exec "$node" /bin/ctr \
      --address /run/k3s/containerd/containerd.sock \
      --namespace k8s.io images ls 2>&1)" || {
      echo "ERREUR : impossible de lire les images sur $node : $images" >&2
      return 1
    }

    for image in "$API_IMAGE" "$FRONTEND_IMAGE"; do
      if ! grep -Fq "$image" <<< "$images"; then
        echo "ERREUR : image absente sur $node : $image" >&2
        return 1
      fi
    done
    echo "Images API et frontend présentes sur $node."
  done < <(k3d_expected_nodes)
}

import_k3d_images_with_retry() {
  local attempt
  for attempt in 1 2 3; do
    log "Import des images dans K3d (tentative $attempt/3)"
    if "$K3D_BIN" image import --cluster "$CLUSTER_NAME" "$API_IMAGE" "$FRONTEND_IMAGE"; then
      if verify_k3d_images_on_all_nodes; then
        log "Les deux images sont vérifiées sur tous les nœuds K3d."
        return 0
      fi
    else
      echo "L'import K3d a échoué à la tentative $attempt/3." >&2
    fi

    if [[ "$attempt" -lt 3 ]]; then
      log "Attente du runtime containerd avant une nouvelle tentative d'import"
      wait_for_k3d_containerd || true
      sleep "$((attempt * 3))"
    fi
  done

  echo "ERREUR : les images API/frontend n'ont pas pu être importées et vérifiées sur les $((K3D_SERVERS + K3D_AGENTS)) nœuds." >&2
  return 1
}

build_local_application_images() {
  command -v docker >/dev/null 2>&1 || die "Docker est requis pour construire les images locales du projet."
  # Le laboratoire doit tester les images du commit courant, jamais une image distante potentiellement obsolète.
  log "Construction des images API et frontend depuis la branche courante"
  docker build --tag "$API_IMAGE" --file backend/Dockerfile backend
  log "Compilation du frontend statique pour K3d (Vite n'est pas exposé en mode développement)"
  docker build --tag "$FRONTEND_IMAGE" --file frontend/Dockerfile.k8s frontend

  case "$TARGET_CONTEXT" in
    k3d-*)
      [[ -x "$K3D_BIN" ]] || die "Le binaire k3d local est introuvable pour importer les images."
      if [[ "${TARGET_CONTEXT#k3d-}" == "$CLUSTER_NAME" ]]; then
        wait_for_k3d_containerd || die "Containerd n'est pas prêt sur tous les nœuds K3d."
        import_k3d_images_with_retry || die "Échec de l'import vérifié des images K3d."
      else
        "$K3D_BIN" image import --cluster "${TARGET_CONTEXT#k3d-}" "$API_IMAGE" "$FRONTEND_IMAGE"
      fi
      ;;
    kind-*)
      command -v kind >/dev/null 2>&1 || die "kind est requis pour importer les images dans $TARGET_CONTEXT."
      kind load docker-image "$API_IMAGE" "$FRONTEND_IMAGE" --name "${TARGET_CONTEXT#kind-}"
      ;;
    minikube)
      command -v minikube >/dev/null 2>&1 || die "minikube est requis pour importer les images."
      minikube image load "$API_IMAGE"
      minikube image load "$FRONTEND_IMAGE"
      ;;
    *)
      die "Import d'images locales non pris en charge pour le contexte $TARGET_CONTEXT."
      ;;
  esac
  log "Images locales importées : API et frontend issus du code de cette branche."
}

verify_catalogue_and_stock() {
  local products stores paris_id product_id availability
  products="$(curl --fail --silent --show-error "http://127.0.0.1:8000/products")"
  stores="$(curl --fail --silent --show-error "http://127.0.0.1:8000/stores")"

  printf '%s' "$products" | python3 -c 'import json,sys; p=json.load(sys.stdin); expected={f"PME-DEMO-{i:03d}" for i in range(1,7)}; actual={x.get("sku") for x in p}; assert len(p)==6 and actual==expected, f"Catalogue inattendu : {p!r}"; print("Catalogue API : six ouvrages vérifiés.")'
  printf '%s' "$stores" | python3 -c 'import json,sys; s=json.load(sys.stdin); assert len(s)==2 and any(x.get("code")=="DEMO-PARIS" for x in s), f"Magasins inattendus : {s!r}"; print("Magasins : Paris et Lyon vérifiés.")'

  paris_id="$(printf '%s' "$stores" | python3 -c 'import json,sys; print(next(x["id"] for x in json.load(sys.stdin) if x["code"]=="DEMO-PARIS"))')"
  product_id="$(printf '%s' "$products" | python3 -c 'import json,sys; print(next(x["id"] for x in json.load(sys.stdin) if x["sku"]=="PME-DEMO-001"))')"
  availability="$(curl --fail --silent --show-error "http://127.0.0.1:8000/stores/$paris_id/products/$product_id/availability")"
  printf '%s' "$availability" | python3 -c 'import json,sys; a=json.load(sys.stdin); q=a.get("quantity"); assert isinstance(q,int) and q>=0 and a.get("available") is (q>0), f"Disponibilité incohérente : {a!r}"; print("Disponibilité vérifiée (stock Paris : %s, disponible=%s)." % (q, a.get("available")))'

  curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/products" | python3 -c 'import json,sys; p=json.load(sys.stdin); expected={f"PME-DEMO-{i:03d}" for i in range(1,7)}; actual={x.get("sku") for x in p}; assert len(p)==6 and actual==expected, f"Proxy frontend inattendu : {p!r}"; print("Proxy frontend : six produits vérifiés.")'
}

verify_frontend_static_assets() {
  local expected_keycloak_url="$1"
  local expected_frontend_url="$2"
  log "Vérification des fichiers React compilés servis à travers Traefik"
  python3 - "$EDGE_LOCAL_PORT" "$expected_keycloak_url" "$expected_frontend_url" <<'PY'
from html.parser import HTMLParser
from urllib.request import urlopen
import sys

port, expected_keycloak, expected_frontend = sys.argv[1:]
base = f"http://127.0.0.1:{port}"

class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.javascript = []
        self.stylesheets = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "script" and attrs.get("src"):
            self.javascript.append(attrs["src"])
        if tag == "link" and "stylesheet" in attrs.get("rel", "").split():
            if attrs.get("href"):
                self.stylesheets.append(attrs["href"])

with urlopen(base + "/", timeout=10) as response:
    html = response.read().decode("utf-8")
    assert response.status == 200
    assert 'id="root"' in html, "Le point de montage React est absent."
    assert "/src/main.jsx" not in html, "Le frontend servi est encore le serveur Vite de développement."
    assert "/@vite/client" not in html and "/@fs/" not in html, "Un chemin interne Vite est encore publié."

parser = Assets()
parser.feed(html)
javascript = [item for item in parser.javascript if item.startswith("/assets/") and item.endswith(".js")]
stylesheets = [item for item in parser.stylesheets if item.startswith("/assets/") and item.endswith(".css")]
assert javascript, f"Aucun bundle JavaScript compilé trouvé dans index.html : {parser.javascript!r}"

for asset in javascript + stylesheets:
    with urlopen(base + asset, timeout=10) as response:
        payload = response.read()
        content_type = response.headers.get("Content-Type", "").lower()
        assert response.status == 200 and payload, f"Asset vide ou inaccessible : {asset}"
        if asset.endswith(".js"):
            assert "javascript" in content_type, f"Mauvais Content-Type pour {asset}: {content_type}"
            assert b"/@fs/" not in payload, f"Bundle de développement Vite détecté dans {asset}"
        else:
            assert "text/css" in content_type, f"Mauvais Content-Type pour {asset}: {content_type}"

with urlopen(base + "/runtime-config.js", timeout=10) as response:
    runtime_config = response.read().decode("utf-8")
    assert response.status == 200
    assert expected_keycloak in runtime_config, "URL Keycloak runtime différente du ConfigMap."
    assert expected_frontend in runtime_config, "Origine frontend runtime différente du ConfigMap."
    assert '"/api"' in runtime_config, "Base URL de l'API runtime absente."

with urlopen(base + "/healthz", timeout=10) as response:
    assert response.status == 200 and response.read().strip() == b"ok"

print(f"Frontend statique vérifié : {len(javascript)} bundle(s) JS, {len(stylesheets)} feuille(s) CSS, runtime OIDC/API cohérent.")
PY
}

seed_observability_metrics() {
  log "Génération d'un trafic de lecture contrôlé pour les graphiques API"
  for request in {1..30}; do
    curl --fail --silent --show-error "http://127.0.0.1:8000/products" >/dev/null
    curl --fail --silent --show-error "http://127.0.0.1:8000/stores" >/dev/null
  done

  log "Publication de cinq événements de commande via la Transactional Outbox"
  local event_id
  for event in {1..5}; do
    event_id="$(kube -n "$NAMESPACE" exec deployment/api -- python -m app.ops.kafka_outbox_smoke seed | tail -n 1)"
    [[ "$event_id" =~ ^[0-9a-fA-F-]{36}$ ]] || die "L'outil Outbox n'a pas retourné un identifiant d'événement valide."
    kube -n "$NAMESPACE" exec deployment/api -- python -m app.ops.kafka_outbox_smoke verify "$event_id"
  done

  log "Vérification de la découverte de chaque Pod API et consommateur Kafka"
  local targets_response discovery_ready="false"
  for attempt in {1..30}; do
    targets_response="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/targets?state=active" 2>/dev/null || true)"
    if printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
expected = {
    "fastapi": "API",
    "kafka-order-audit-consumer": "consommateur Kafka",
}
for job, label in expected.items():
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    if len(addresses) < 2:
        raise SystemExit(
            f"Prometheus doit scrapper chaque Pod {label} : "
            f"{len(addresses)} cible(s) UP trouvée(s)."
        )
    print(f"Prometheus scrappe {len(addresses)} Pods {label} séparément.")
' >/dev/null 2>&1; then
      discovery_ready="true"
      break
    fi
    sleep 2
  done
  [[ "$discovery_ready" == "true" ]] || {
    printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
for job, label in (("fastapi", "API"), ("kafka-order-audit-consumer", "consommateur Kafka")):
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    print(f"{label} : {len(addresses)} cible(s) Prometheus UP.")
' 2>/dev/null || true
    die "Prometheus n'a pas découvert séparément les deux réplicas API et les deux consommateurs Kafka après 60 secondes."
  }
  printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
for job, label in (("fastapi", "API"), ("kafka-order-audit-consumer", "consommateur Kafka")):
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    print(f"Prometheus scrappe {len(addresses)} Pods {label} séparément.")
'

  log "Attente du scrape Prometheus des cinq événements Kafka"
  local observed="false"
  local metrics_response
  for attempt in {1..30}; do
    metrics_response="$(curl --fail --silent --show-error --get --data-urlencode 'query=sum(pme_order_events_processed_total{job="kafka-order-audit-consumer"})' "http://127.0.0.1:9090/api/v1/query" 2>/dev/null || true)"
    if printf '%s' "$metrics_response" | python3 -c '
import json, sys
rows = json.load(sys.stdin).get("data", {}).get("result", [])
value = sum((float(row["value"][1]) for row in rows), 0.0)
if value < 5:
    raise SystemExit(1)
' >/dev/null 2>&1; then
      observed="true"
      break
    fi
    sleep 2
  done
  [[ "$observed" == "true" ]] || die "Prometheus n'a pas observé les cinq événements traités par Kafka sur l'ensemble des Pods."

  if [[ -n "${CODESPACE_NAME-}" ]]; then
    command -v uv >/dev/null 2>&1 || die "uv est requis dans Codespaces pour exécuter le scénario de refus Keycloak et vérifier Grafana."
    local keycloak_password grafana_password keycloak_public_url
    keycloak_password="$(python3 - "$ROOT_DIR/.local/k8s-demo-secrets.env" KEYCLOAK_ADMIN_PASSWORD <<'PY'
import sys
from pathlib import Path
values = dict(line.split("=", 1) for line in Path(sys.argv[1]).read_text().splitlines() if "=" in line)
print(values.get(sys.argv[2], ""))
PY
)"
    grafana_password="$(python3 - "$ROOT_DIR/.local/k8s-demo-secrets.env" GRAFANA_ADMIN_PASSWORD <<'PY'
import sys
from pathlib import Path
values = dict(line.split("=", 1) for line in Path(sys.argv[1]).read_text().splitlines() if "=" in line)
print(values.get(sys.argv[2], ""))
PY
)"
    [[ -n "$keycloak_password" && -n "$grafana_password" ]] || die "Les secrets Keycloak/Grafana sont absents du fichier local."

    # L'émetteur OIDC doit être l'URL publique réellement publiée par le ConfigMap :
    # HTTPS via le domaine de transfert Codespaces, HTTP localhost en exécution locale.
    # Les opérations d'administration restent sur le port-forward interne.
    keycloak_public_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}')"
    public_frontend_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.FRONTEND_PUBLIC_URL}')"
    public_api_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.API_PUBLIC_URL}')"
    case "$keycloak_public_url" in
      http://*|https://*) ;;
      *) die "URL OIDC publique absente ou invalide dans le ConfigMap pme-public-urls." ;;
    esac

    log "URL OIDC publique détectée pour la sonde : $keycloak_public_url"
    log "Simulation d'une authentification refusée et d'un accès API anonyme"
    KEYCLOAK_ADMIN_PASSWORD="$keycloak_password" \
      PME_EDGE_PORT="$EDGE_LOCAL_PORT" \
      FRONTEND_PUBLIC_URL="$public_frontend_url" \
      API_PUBLIC_URL="$public_api_url" \
      KEYCLOAK_PUBLIC_URL="$keycloak_public_url" \
      KEYCLOAK_INTERNAL_URL="http://127.0.0.1:8081" \
      API_BASE_URL="http://127.0.0.1:8000" \
      PROMETHEUS_URL="http://127.0.0.1:9090" \
      PYTHONPATH="$ROOT_DIR/backend${PYTHONPATH:+:$PYTHONPATH}" \
      uv run --project backend --locked --extra dev python scripts/simulate_keycloak_failed_login.py

    log "Validation des dashboards et requêtes PromQL depuis Grafana"
    GRAFANA_ADMIN_PASSWORD="$grafana_password" \
      GRAFANA_URL="http://127.0.0.1:3000" \
      PROMETHEUS_URL="http://127.0.0.1:9090" \
      uv run --project backend --locked --extra dev python scripts/check_observability_stack.py
  else
    log "Trafic API et événements Kafka préchargés ; la simulation Keycloak/Grafana complète s'exécute dans le Codespace."
  fi
}

print_urls() {
  local frontend keycloak api grafana prometheus
  if [[ -n "${CODESPACE_NAME-}" && -n "${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN-}" ]]; then
    local domain="$GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"
    frontend="https://$CODESPACE_NAME-${EDGE_LOCAL_PORT}.$domain"
    keycloak="https://$CODESPACE_NAME-8081.$domain"
    api="https://$CODESPACE_NAME-8000.$domain"
    grafana="https://$CODESPACE_NAME-3000.$domain"
    prometheus="https://$CODESPACE_NAME-9090.$domain"
  else
    frontend="http://localhost:${EDGE_LOCAL_PORT}"
    keycloak="http://localhost:8081"
    api="http://localhost:8000"
    grafana="http://localhost:3000"
    prometheus="http://localhost:9090"
  fi

  printf '\n=== La Petite Maison de l’Épouvante — laboratoire Kubernetes ===\n'
  printf 'Boutique / entrée Traefik : %s\n' "$frontend"
  printf 'OIDC public (realm pme)   : %s/realms/pme\n' "$frontend"
  printf 'Console Keycloak (privée) : %s/admin/\n' "$keycloak"
  printf 'API publique              : %s/api\n' "$frontend"
  printf 'API directe (privée)      : %s/health\n' "$api"
  printf 'Grafana     : %s (compte admin)\n' "$grafana"
  printf 'Prometheus  : %s\n' "$prometheus"
  printf 'Secrets     : %s/.local/k8s-demo-secrets.env\n' "$ROOT_DIR"
  printf 'Compte client : client-demo (rôle customer)\n'
  printf 'Compte admin métier : admin-demo (rôles customer, admin)\n'
  printf '%s\n' "Comptes métier : grep -E '^(PME_CUSTOMER_PASSWORD|PME_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env"
  printf '%s\n' "Admin Keycloak/Grafana : grep -E '^(KEYCLOAK_ADMIN_PASSWORD|GRAFANA_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env"
  printf 'Logs        : %s\n' "$LOG_DIR"
  printf '\nLes ports Codespaces restent privés par défaut.\n'
  printf 'Pour arrêter les accès et mettre le cluster en pause : bash scripts/k8s-demo.sh stop\n'
}

run_status() {
  ensure_kubectl
  check_selected_context
  log "Contexte Kubernetes : $TARGET_CONTEXT"
  kube get nodes -o wide -L pme.io/role -L topology.kubernetes.io/zone
  kube -n "$NAMESPACE" get pods -o wide
  kube -n "$NAMESPACE" get jobs
}

run_stop() {
  log "Arrêt des port-forward locaux"
  stop_forwards

  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    if [[ -x "$K3D_BIN" ]] && cluster_exists; then
      "$K3D_BIN" cluster stop "$CLUSTER_NAME"
      log "Cluster k3d arrêté. Les données du cluster ne sont pas supprimées."
    else
      log "Aucun cluster k3d $CLUSTER_NAME à arrêter."
    fi
  else
    log "Cluster $TARGET_CONTEXT laissé intact (contexte externe au cluster k3d PME)."
  fi
}

run_up() {
  ensure_kubectl
  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    ensure_cluster
  else
    check_selected_context
    verify_custom_worker_nodes
    log "Réutilisation du cluster local existant : $TARGET_CONTEXT"
  fi

  kube get nodes --request-timeout=30s >/dev/null || die "Le cluster $TARGET_CONTEXT ne répond pas."
  wait_for_traefik_addon
  build_local_application_images
  PATH="$TOOL_BIN:$PATH" PME_EDGE_PORT="$EDGE_LOCAL_PORT" KUBE_CONTEXT="$TARGET_CONTEXT" bash "$ROOT_DIR/scripts/bootstrap-k8s-demo.sh"

  log "Suppression des anciens Jobs ponctuels (migrations et provisionnement idempotents)"
  kube -n "$NAMESPACE" delete job \
    pme-db-migrate \
    pme-keycloak-client-config \
    pme-keycloak-demo-users \
    pme-kafka-init \
    pme-postgres-exporter-init \
    --ignore-not-found

  log "Déploiement Kustomize dans le namespace $NAMESPACE"
  kube apply -k deploy/k8s/overlays/demo

  # Les images locales gardent des tags stables : forcer un nouveau PodTemplate
  # garantit que les Pods réutilisent bien les images fraîchement importées.
  # Tous les processus backend utilisent la même image API (API et workers).
  # Prometheus monte sa configuration avec subPath et doit aussi redémarrer.
  log "Redémarrage contrôlé de Keycloak, de l'API, du frontend, des workers et de Prometheus"
  for deployment in api frontend outbox-relay order-audit-consumer prometheus; do
    kube -n "$NAMESPACE" rollout restart "deployment/$deployment"
  done
  kube -n "$NAMESPACE" rollout restart statefulset/keycloak

  log "Attente de PostgreSQL, Keycloak et Kafka"
  kube -n "$NAMESPACE" rollout status statefulset/postgres --timeout=300s
  kube -n "$NAMESPACE" rollout status statefulset/keycloak --timeout=360s
  kube -n "$NAMESPACE" rollout status statefulset/kafka --timeout=360s

  log "Attente de l'initialisation du compte de métriques PostgreSQL"
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-postgres-exporter-init --timeout=600s

  log "Attente des migrations, de la configuration OIDC et des topics Kafka"
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-db-migrate --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-keycloak-client-config --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-keycloak-demo-users --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-kafka-init --timeout=600s

  log "Attente de l'API, des workers et de la supervision"
  for deployment in api frontend outbox-relay order-audit-consumer postgres-exporter prometheus grafana; do
    kube -n "$NAMESPACE" rollout status "deployment/$deployment" --timeout=360s
  done

  log "Création idempotente des données de démonstration"
  kube -n "$NAMESPACE" exec deployment/api -- python -m app.seed_demo

  local bind_notice
  bind_notice="127.0.0.1"
  if [[ -n "${CODESPACE_NAME-}" ]]; then
    bind_notice="0.0.0.0 (port-forward Codespaces)"
  fi
  log "Démarrage des port-forward sur $bind_notice"
  start_port_forward edge traefik "$EDGE_LOCAL_PORT" 80 kube-system
  start_port_forward keycloak keycloak 8081 8080
  start_port_forward api api 8000 8000
  start_port_forward grafana grafana 3000 3000
  start_port_forward prometheus prometheus 9090 9090

  log "Contrôles HTTP et vérification du catalogue"
  wait_http "http://127.0.0.1:8000/ready"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/runtime-config.js"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/healthz"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/realms/pme/.well-known/openid-configuration"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html"
  wait_http "http://127.0.0.1:3000/api/health"
  wait_http "http://127.0.0.1:9090/-/ready"

  log "Vérification de l'entrée Traefik, des en-têtes et des refus d'accès"
  public_oidc_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}')"
  public_frontend_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls -o jsonpath='{.data.FRONTEND_PUBLIC_URL}')"
  verify_frontend_static_assets "$public_oidc_url" "$public_frontend_url"
  edge_discovery="$(curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/realms/pme/.well-known/openid-configuration")"
  printf '%s' "$edge_discovery" | python3 -c 'import json,sys; d=json.load(sys.stdin); expected=sys.argv[1]+"/realms/pme"; assert d.get("issuer")==expected, f"Issuer OIDC inattendu : {d.get(chr(105)+chr(115)+chr(115)+chr(117)+chr(101)+chr(114))!r}, attendu {expected!r}"; print("Issuer OIDC public confirmé derrière Traefik.")' "$public_oidc_url"
  edge_headers="$(curl --silent --show-error --head "http://127.0.0.1:${EDGE_LOCAL_PORT}/")"
  silent_sso_headers="$(curl --silent --show-error --head "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html")"
  printf '%s' "$silent_sso_headers" | grep -iq '^X-Frame-Options: SAMEORIGIN' || die "Le callback OIDC silencieux doit autoriser uniquement l'intégration same-origin."
  printf '%s' "$silent_sso_headers" | grep -iq '^X-Content-Type-Options: nosniff' || die "L'en-tête nosniff est absent du callback OIDC silencieux."
  printf '%s' "$silent_sso_headers" | grep -Fiq "Content-Security-Policy: default-src 'none'; script-src 'unsafe-inline'; frame-ancestors 'self'; base-uri 'none'" || die "La CSP restrictive du callback OIDC silencieux est absente."
  curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html" | grep -Fq 'parent.postMessage(location.href, location.origin)' || die "Le callback OIDC silencieux servi par le frontend est incomplet."
  for header in "Strict-Transport-Security:" "X-Content-Type-Options: nosniff" "X-Frame-Options: DENY" "Referrer-Policy: strict-origin-when-cross-origin"; do
    printf '%s' "$edge_headers" | grep -iq "$header" || die "En-tête de sécurité absent de la réponse Traefik : $header"
  done
  api_denial="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/auth/me" || true)"
  [[ "$api_denial" == "401" ]] || die "La route API via Traefik devait refuser l'accès anonyme avec HTTP 401, reçu $api_denial."
  admin_denial="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/admin/products?limit=100" || true)"
  [[ "$admin_denial" == "401" ]] || die "La route administrative API devait refuser l'accès anonyme avec HTTP 401, reçu $admin_denial."
  admin_console_code="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/admin/realms/master" || true)"
  [[ "$admin_console_code" == "404" ]] || die "Le chemin Keycloak /admin doit rester non routé par Traefik (HTTP 404 attendu, reçu $admin_console_code)."
  log "Traefik : OIDC public, API protégée (401), console Keycloak non routée et en-têtes de sécurité confirmés."

  log "Vérification des cibles Prometheus, de PostgreSQL et des alertes"
  local targets_json query_json rules_json
  local prometheus_ready="false"
  for attempt in {1..30}; do
    targets_json="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/targets?state=active" 2>/dev/null || true)"
    if [[ -n "$targets_json" ]] && printf '%s' "$targets_json" | python3 -c '
import json, sys
data = json.load(sys.stdin)["data"]["activeTargets"]
expected = {"fastapi", "postgres", "keycloak", "kafka-order-audit-consumer"}
states = {target["labels"].get("job"): target["health"] for target in data}
missing = expected - set(states)
down = {name: states.get(name) for name in expected if states.get(name) != "up"}
if missing or down:
    raise SystemExit(f"Cibles manquantes={sorted(missing)}, indisponibles={down}")
' >/dev/null 2>&1; then
      query_json="$(curl --fail --silent --show-error --get --data-urlencode 'query=pg_up' "http://127.0.0.1:9090/api/v1/query" 2>/dev/null || true)"
      if [[ -n "$query_json" ]] && printf '%s' "$query_json" | python3 -c '
import json, sys
results = json.load(sys.stdin).get("data", {}).get("result", [])
values = [
    float(item["value"][1])
    for item in results
    if isinstance(item.get("value"), list) and len(item["value"]) == 2
]
if not any(value == 1.0 for value in values):
    raise SystemExit("La métrique pg_up ne confirme pas une connexion PostgreSQL valide.")
' >/dev/null 2>&1; then
        rules_json="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/rules?type=alert" 2>/dev/null || true)"
        if [[ -n "$rules_json" ]] && printf '%s' "$rules_json" | python3 -c '
import json, sys
groups = json.load(sys.stdin).get("data", {}).get("groups", [])
names = {rule.get("name") for group in groups for rule in group.get("rules", [])}
required = {"PmeScrapeTargetDown", "PmePostgresUnavailable", "PmeKafkaOrderConsumerDeadLettered"}
missing = required - names
if missing:
    raise SystemExit(f"Règles Prometheus absentes : {sorted(missing)}")
' >/dev/null 2>&1; then
          prometheus_ready="true"
          break
        fi
      fi
    fi
    sleep 2
  done
  [[ "$prometheus_ready" == "true" ]] || die "Prometheus n'a pas rendu UP les quatre cibles, confirmé pg_up=1 et chargé les alertes dans les 60 secondes."
  log "Prometheus : 4 cibles métier UP, PostgreSQL joignable et règles d'alerte chargées."

  local keycloak_code
  keycloak_code="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:8081/realms/pme/.well-known/openid-configuration" || true)"
  case "$keycloak_code" in
    200|301|302|303|307|308) log "Endpoint OIDC Keycloak joignable (HTTP $keycloak_code)" ;;
    *) die "Endpoint OIDC Keycloak non disponible (HTTP $keycloak_code)." ;;
  esac

  verify_catalogue_and_stock
  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    seed_observability_metrics
  log "Vérification finale de la topologie, du quorum etcd et du placement des workloads"
    validate_lab_topology --namespace "$NAMESPACE"
  fi
  kube -n "$NAMESPACE" get pods -o wide
  print_urls
}

case "$ACTION" in
  status)
    run_status
    ;;
  stop)
    run_stop
    ;;
  up)
    trap 'rc=$?; if [[ "$rc" -ne 0 ]]; then echo; echo "Le déploiement a échoué. Diagnostic Kubernetes :" >&2; show_diagnostics >&2; fi' EXIT
    run_up
    trap - EXIT
    ;;
esac
\n'"$node_names"

label_local_cluster_nodes() {
  local index zone node
  for ((index = 0; index < K3D_SERVERS; index++)); do
    node="k3d-${CLUSTER_NAME}-server-${index}"
    zone="lab-zone-$((index + 1))"
    kube label node "$node" \
      pme.io/role=control-plane \
      topology.kubernetes.io/zone="$zone" --overwrite
  done

  for ((index = 0; index < K3D_AGENTS; index++)); do
    node="k3d-${CLUSTER_NAME}-agent-${index}"
    zone="lab-zone-$((index % 3 + 1))"
    kube label node "$node" \
      pme.io/role=worker \
      topology.kubernetes.io/zone="$zone" --overwrite
  done
}

validate_lab_topology() {
  PATH="$TOOL_BIN:$PATH" python3 "$ROOT_DIR/scripts/check_k3d_lab_topology.py" \
    --context "$TARGET_CONTEXT" \
    --expected-servers "$K3D_SERVERS" \
    --expected-agents "$K3D_AGENTS" "$@"
}

verify_custom_worker_nodes() {
  local workers
  workers="$(kube get nodes -l pme.io/role=worker -o name)"
  [[ -n "$workers" ]] || die "Le contexte local personnalisé doit avoir au moins un nœud portant pme.io/role=worker avant d'utiliser l'overlay de démonstration."
}

cluster_exists() {
  "$K3D_BIN" cluster list 2>/dev/null | awk -v cluster="$CLUSTER_NAME" '$1 == cluster { found=1 } END { exit !found }'
}

ensure_cluster() {
  ensure_k3d
  command -v docker >/dev/null 2>&1 || die "Docker CLI introuvable dans ce Codespace."
  docker info >/dev/null 2>&1 || die "Le moteur Docker n'est pas disponible. Vérifie que le Codespace a bien son moteur Docker."

  if cluster_exists; then
    log "Réutilisation du cluster K3d unique $CLUSTER_NAME"
    "$K3D_BIN" cluster start "$CLUSTER_NAME"
  else
    log "Création du cluster K3d $CLUSTER_NAME : $K3D_SERVERS serveurs etcd + $K3D_AGENTS agents"
    "$K3D_BIN" cluster create "$CLUSTER_NAME" \
      --image "$K3S_IMAGE" \
      --servers "$K3D_SERVERS" \
      --agents "$K3D_AGENTS" \
      --subnet auto \
      --wait --timeout 600s \
      --kubeconfig-update-default --kubeconfig-switch-context=false
  fi

  "$K3D_BIN" kubeconfig merge "$CLUSTER_NAME" --kubeconfig-merge-default --kubeconfig-switch-context=false >/dev/null
  kube config get-contexts -o name | grep -Fxq "$TARGET_CONTEXT" || die "Le contexte $TARGET_CONTEXT n'a pas été créé dans kubeconfig."

  verify_local_cluster_shape
  label_local_cluster_nodes
  validate_lab_topology
}

check_selected_context() {
  if [[ "$CUSTOM_CONTEXT" == "true" ]]; then
    ensure_kubectl
    kube config get-contexts -o name | grep -Fxq "$TARGET_CONTEXT" || die "Le contexte local $TARGET_CONTEXT n'existe pas dans kubeconfig."
  fi
}

stop_one_forward() {
  local name="$1" pid_file pid command_line
  pid_file="$PID_DIR/$name.pid"
  [[ -f "$pid_file" ]] || return 0
  pid="$(cat "$pid_file" 2>/dev/null || true)"

  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    command_line="$(ps -p "$pid" -o args= 2>/dev/null || true)"
    if [[ "$command_line" == *"port-forward"* ]]; then
      kill "$pid" 2>/dev/null || true
      for _ in {1..5}; do
        kill -0 "$pid" 2>/dev/null || break
        sleep 1
      done
      kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
    fi
  fi
  rm -f "$pid_file"
}

stop_forwards() {
  for name in edge frontend keycloak api grafana prometheus; do
    stop_one_forward "$name"
  done
}

show_diagnostics() {
  echo
  echo "État des nœuds :"
  kube get nodes -o wide 2>/dev/null || true

  echo
  echo "URL OIDC publique configurée (aucun secret affiché) :"
  kube -n "$NAMESPACE" get configmap pme-public-urls \
    -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}' 2>/dev/null || true
  echo

  echo
  echo "État des Pods et des Jobs dans $NAMESPACE :"
  kube -n "$NAMESPACE" get pods -o wide 2>/dev/null || true
  kube -n "$NAMESPACE" get jobs 2>/dev/null || true

  echo
  echo "Derniers événements Kubernetes :"
  kube -n "$NAMESPACE" get events --sort-by=.lastTimestamp 2>/dev/null | tail -n 30 || true

  echo
  echo "Journaux ciblés (frontend, Keycloak, API, Prometheus, Traefik) :"
  kube -n "$NAMESPACE" logs deployment/frontend --all-containers=true --tail=80 2>/dev/null || true
  kube -n "$NAMESPACE" logs statefulset/keycloak --all-containers=true --tail=40 2>/dev/null || true
  kube -n "$NAMESPACE" logs deployment/api --all-containers=true --tail=40 2>/dev/null || true
  kube -n "$NAMESPACE" logs deployment/prometheus --all-containers=true --tail=40 2>/dev/null || true
  kube -n kube-system logs deployment/traefik --all-containers=true --tail=40 2>/dev/null || true

  echo
  echo "Journaux des port-forward locaux :"
  local forward_log
  for forward_log in edge keycloak api prometheus grafana; do
    if [[ -f "$LOG_DIR/$forward_log.log" ]]; then
      echo "--- $forward_log ---"
      tail -n 20 "$LOG_DIR/$forward_log.log" 2>/dev/null || true
    fi
  done

  if [[ "$TARGET_CONTEXT" == "$DEFAULT_CONTEXT" ]] && command -v docker >/dev/null 2>&1; then
    echo
    echo "Vérification containerd sur les nœuds K3d :"
    local node
    while IFS= read -r node; do
      if docker exec "$node" /bin/ctr \
        --address /run/k3s/containerd/containerd.sock version 2>&1; then
        echo "containerd OK : $node"
      else
        echo "containerd indisponible : $node"
      fi
    done < <(k3d_expected_nodes)
  fi
}

start_port_forward() {
  local name="$1" service="$2" local_port="$3" target_port="$4" namespace="${5:-$NAMESPACE}" pid_file log_file bind_address pid command_line
  pid_file="$PID_DIR/$name.pid"
  log_file="$LOG_DIR/$name.log"

  stop_one_forward "$name"

  if python3 - "$local_port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
  then
    die "Le port local $local_port est déjà utilisé. Arrête le service qui l'occupe, puis relance le script."
  fi

  bind_address="127.0.0.1"
  if [[ -n "${CODESPACE_NAME-}" ]]; then
    bind_address="0.0.0.0"
  fi

  log "Ouverture du port-forward $service : $local_port -> $target_port"
  nohup "$KUBECTL_BIN" --context "$TARGET_CONTEXT" -n "$namespace" port-forward --address "$bind_address" "svc/$service" "$local_port:$target_port" > "$log_file" 2>&1 < /dev/null &
  pid="$!"
  printf '%s\n' "$pid" > "$pid_file"

  for _ in {1..20}; do
    if ! kill -0 "$pid" 2>/dev/null; then
      cat "$log_file" >&2 || true
      die "Le port-forward $service s'est arrêté prématurément."
    fi
    if python3 - "$local_port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
    then
      return 0
    fi
    sleep 1
  done

  cat "$log_file" >&2 || true
  die "Le port $local_port n'est pas devenu disponible pour $service."
}

wait_for_traefik_addon() {
  local attempt found="false"
  log "Attente de l'installation de l'add-on Traefik par K3s (maximum 5 minutes)"
  for attempt in {1..100}; do
    if kube -n kube-system get deployment traefik >/dev/null 2>&1; then
      found="true"
      break
    fi
    sleep 3
  done

  [[ "$found" == "true" ]] || {
    kube -n kube-system get pods -o wide >&2 || true
    die "Le Deployment Traefik fourni par K3s n'est pas apparu dans kube-system après 5 minutes."
  }

  kube -n kube-system rollout status deployment/traefik --timeout=300s
  kube wait --for=condition=Established crd/middlewares.traefik.io --timeout=120s
  log "Traefik est prêt et ses CRD Middleware sont établies."
}

wait_http() {
  local url="$1"
  for _ in {1..40}; do
    if curl --connect-timeout 3 --max-time 8 --fail --silent "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  die "Le service ne répond pas sur $url."
}

k3d_expected_nodes() {
  local index
  for ((index = 0; index < K3D_SERVERS; index++)); do
    printf 'k3d-%s-server-%s\n' "$CLUSTER_NAME" "$index"
  done
  for ((index = 0; index < K3D_AGENTS; index++)); do
    printf 'k3d-%s-agent-%s\n' "$CLUSTER_NAME" "$index"
  done
}

wait_for_k3d_containerd() {
  local attempt node all_ready
  log "Vérification de containerd sur les $((K3D_SERVERS + K3D_AGENTS)) nœuds K3d"
  for attempt in {1..30}; do
    all_ready="true"
    while IFS= read -r node; do
      if ! docker exec "$node" /bin/ctr \
        --address /run/k3s/containerd/containerd.sock version >/dev/null 2>&1; then
        all_ready="false"
        break
      fi
    done < <(k3d_expected_nodes)

    if [[ "$all_ready" == "true" ]]; then
      log "Containerd répond sur tous les nœuds K3d."
      return 0
    fi
    sleep 2
  done

  echo "ERREUR : containerd ne répond pas sur tous les nœuds après 60 secondes." >&2
  while IFS= read -r node; do
    if docker inspect "$node" >/dev/null 2>&1; then
      docker exec "$node" sh -c 'ps | grep "[c]ontainerd" || true' >&2 || true
    else
      echo "Nœud Docker absent : $node" >&2
    fi
  done < <(k3d_expected_nodes)
  return 1
}

verify_k3d_images_on_all_nodes() {
  local node images image
  while IFS= read -r node; do
    images="$(docker exec "$node" /bin/ctr \
      --address /run/k3s/containerd/containerd.sock \
      --namespace k8s.io images ls 2>&1)" || {
      echo "ERREUR : impossible de lire les images sur $node : $images" >&2
      return 1
    }

    for image in "$API_IMAGE" "$FRONTEND_IMAGE"; do
      if ! grep -Fq "$image" <<< "$images"; then
        echo "ERREUR : image absente sur $node : $image" >&2
        return 1
      fi
    done
    echo "Images API et frontend présentes sur $node."
  done < <(k3d_expected_nodes)
}

import_k3d_images_with_retry() {
  local attempt
  for attempt in 1 2 3; do
    log "Import des images dans K3d (tentative $attempt/3)"
    if "$K3D_BIN" image import --cluster "$CLUSTER_NAME" "$API_IMAGE" "$FRONTEND_IMAGE"; then
      if verify_k3d_images_on_all_nodes; then
        log "Les deux images sont vérifiées sur tous les nœuds K3d."
        return 0
      fi
    else
      echo "L'import K3d a échoué à la tentative $attempt/3." >&2
    fi

    if [[ "$attempt" -lt 3 ]]; then
      log "Attente du runtime containerd avant une nouvelle tentative d'import"
      wait_for_k3d_containerd || true
      sleep "$((attempt * 3))"
    fi
  done

  echo "ERREUR : les images API/frontend n'ont pas pu être importées et vérifiées sur les $((K3D_SERVERS + K3D_AGENTS)) nœuds." >&2
  return 1
}

build_local_application_images() {
  command -v docker >/dev/null 2>&1 || die "Docker est requis pour construire les images locales du projet."
  # Le laboratoire doit tester les images du commit courant, jamais une image distante potentiellement obsolète.
  log "Construction des images API et frontend depuis la branche courante"
  docker build --tag "$API_IMAGE" --file backend/Dockerfile backend
  log "Compilation du frontend statique pour K3d (Vite n'est pas exposé en mode développement)"
  docker build --tag "$FRONTEND_IMAGE" --file frontend/Dockerfile.k8s frontend

  case "$TARGET_CONTEXT" in
    k3d-*)
      [[ -x "$K3D_BIN" ]] || die "Le binaire k3d local est introuvable pour importer les images."
      if [[ "${TARGET_CONTEXT#k3d-}" == "$CLUSTER_NAME" ]]; then
        wait_for_k3d_containerd || die "Containerd n'est pas prêt sur tous les nœuds K3d."
        import_k3d_images_with_retry || die "Échec de l'import vérifié des images K3d."
      else
        "$K3D_BIN" image import --cluster "${TARGET_CONTEXT#k3d-}" "$API_IMAGE" "$FRONTEND_IMAGE"
      fi
      ;;
    kind-*)
      command -v kind >/dev/null 2>&1 || die "kind est requis pour importer les images dans $TARGET_CONTEXT."
      kind load docker-image "$API_IMAGE" "$FRONTEND_IMAGE" --name "${TARGET_CONTEXT#kind-}"
      ;;
    minikube)
      command -v minikube >/dev/null 2>&1 || die "minikube est requis pour importer les images."
      minikube image load "$API_IMAGE"
      minikube image load "$FRONTEND_IMAGE"
      ;;
    *)
      die "Import d'images locales non pris en charge pour le contexte $TARGET_CONTEXT."
      ;;
  esac
  log "Images locales importées : API et frontend issus du code de cette branche."
}

verify_catalogue_and_stock() {
  local products stores paris_id product_id availability
  products="$(curl --fail --silent --show-error "http://127.0.0.1:8000/products")"
  stores="$(curl --fail --silent --show-error "http://127.0.0.1:8000/stores")"

  printf '%s' "$products" | python3 -c 'import json,sys; p=json.load(sys.stdin); expected={f"PME-DEMO-{i:03d}" for i in range(1,7)}; actual={x.get("sku") for x in p}; assert len(p)==6 and actual==expected, f"Catalogue inattendu : {p!r}"; print("Catalogue API : six ouvrages vérifiés.")'
  printf '%s' "$stores" | python3 -c 'import json,sys; s=json.load(sys.stdin); assert len(s)==2 and any(x.get("code")=="DEMO-PARIS" for x in s), f"Magasins inattendus : {s!r}"; print("Magasins : Paris et Lyon vérifiés.")'

  paris_id="$(printf '%s' "$stores" | python3 -c 'import json,sys; print(next(x["id"] for x in json.load(sys.stdin) if x["code"]=="DEMO-PARIS"))')"
  product_id="$(printf '%s' "$products" | python3 -c 'import json,sys; print(next(x["id"] for x in json.load(sys.stdin) if x["sku"]=="PME-DEMO-001"))')"
  availability="$(curl --fail --silent --show-error "http://127.0.0.1:8000/stores/$paris_id/products/$product_id/availability")"
  printf '%s' "$availability" | python3 -c 'import json,sys; a=json.load(sys.stdin); q=a.get("quantity"); assert isinstance(q,int) and q>=0 and a.get("available") is (q>0), f"Disponibilité incohérente : {a!r}"; print("Disponibilité vérifiée (stock Paris : %s, disponible=%s)." % (q, a.get("available")))'

  curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/products" | python3 -c 'import json,sys; p=json.load(sys.stdin); expected={f"PME-DEMO-{i:03d}" for i in range(1,7)}; actual={x.get("sku") for x in p}; assert len(p)==6 and actual==expected, f"Proxy frontend inattendu : {p!r}"; print("Proxy frontend : six produits vérifiés.")'
}

verify_frontend_static_assets() {
  local expected_keycloak_url="$1"
  local expected_frontend_url="$2"
  log "Vérification des fichiers React compilés servis à travers Traefik"
  python3 - "$EDGE_LOCAL_PORT" "$expected_keycloak_url" "$expected_frontend_url" <<'PY'
from html.parser import HTMLParser
from urllib.request import urlopen
import sys

port, expected_keycloak, expected_frontend = sys.argv[1:]
base = f"http://127.0.0.1:{port}"

class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.javascript = []
        self.stylesheets = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "script" and attrs.get("src"):
            self.javascript.append(attrs["src"])
        if tag == "link" and "stylesheet" in attrs.get("rel", "").split():
            if attrs.get("href"):
                self.stylesheets.append(attrs["href"])

with urlopen(base + "/", timeout=10) as response:
    html = response.read().decode("utf-8")
    assert response.status == 200
    assert 'id="root"' in html, "Le point de montage React est absent."
    assert "/src/main.jsx" not in html, "Le frontend servi est encore le serveur Vite de développement."
    assert "/@vite/client" not in html and "/@fs/" not in html, "Un chemin interne Vite est encore publié."

parser = Assets()
parser.feed(html)
javascript = [item for item in parser.javascript if item.startswith("/assets/") and item.endswith(".js")]
stylesheets = [item for item in parser.stylesheets if item.startswith("/assets/") and item.endswith(".css")]
assert javascript, f"Aucun bundle JavaScript compilé trouvé dans index.html : {parser.javascript!r}"

for asset in javascript + stylesheets:
    with urlopen(base + asset, timeout=10) as response:
        payload = response.read()
        content_type = response.headers.get("Content-Type", "").lower()
        assert response.status == 200 and payload, f"Asset vide ou inaccessible : {asset}"
        if asset.endswith(".js"):
            assert "javascript" in content_type, f"Mauvais Content-Type pour {asset}: {content_type}"
            assert b"/@fs/" not in payload, f"Bundle de développement Vite détecté dans {asset}"
        else:
            assert "text/css" in content_type, f"Mauvais Content-Type pour {asset}: {content_type}"

with urlopen(base + "/runtime-config.js", timeout=10) as response:
    runtime_config = response.read().decode("utf-8")
    assert response.status == 200
    assert expected_keycloak in runtime_config, "URL Keycloak runtime différente du ConfigMap."
    assert expected_frontend in runtime_config, "Origine frontend runtime différente du ConfigMap."
    assert '"/api"' in runtime_config, "Base URL de l'API runtime absente."

with urlopen(base + "/healthz", timeout=10) as response:
    assert response.status == 200 and response.read().strip() == b"ok"

print(f"Frontend statique vérifié : {len(javascript)} bundle(s) JS, {len(stylesheets)} feuille(s) CSS, runtime OIDC/API cohérent.")
PY
}

seed_observability_metrics() {
  log "Génération d'un trafic de lecture contrôlé pour les graphiques API"
  for request in {1..30}; do
    curl --fail --silent --show-error "http://127.0.0.1:8000/products" >/dev/null
    curl --fail --silent --show-error "http://127.0.0.1:8000/stores" >/dev/null
  done

  log "Publication de cinq événements de commande via la Transactional Outbox"
  local event_id
  for event in {1..5}; do
    event_id="$(kube -n "$NAMESPACE" exec deployment/api -- python -m app.ops.kafka_outbox_smoke seed | tail -n 1)"
    [[ "$event_id" =~ ^[0-9a-fA-F-]{36}$ ]] || die "L'outil Outbox n'a pas retourné un identifiant d'événement valide."
    kube -n "$NAMESPACE" exec deployment/api -- python -m app.ops.kafka_outbox_smoke verify "$event_id"
  done

  log "Vérification de la découverte de chaque Pod API et consommateur Kafka"
  local targets_response discovery_ready="false"
  for attempt in {1..30}; do
    targets_response="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/targets?state=active" 2>/dev/null || true)"
    if printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
expected = {
    "fastapi": "API",
    "kafka-order-audit-consumer": "consommateur Kafka",
}
for job, label in expected.items():
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    if len(addresses) < 2:
        raise SystemExit(
            f"Prometheus doit scrapper chaque Pod {label} : "
            f"{len(addresses)} cible(s) UP trouvée(s)."
        )
    print(f"Prometheus scrappe {len(addresses)} Pods {label} séparément.")
' >/dev/null 2>&1; then
      discovery_ready="true"
      break
    fi
    sleep 2
  done
  [[ "$discovery_ready" == "true" ]] || {
    printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
for job, label in (("fastapi", "API"), ("kafka-order-audit-consumer", "consommateur Kafka")):
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    print(f"{label} : {len(addresses)} cible(s) Prometheus UP.")
' 2>/dev/null || true
    die "Prometheus n'a pas découvert séparément les deux réplicas API et les deux consommateurs Kafka après 60 secondes."
  }
  printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
for job, label in (("fastapi", "API"), ("kafka-order-audit-consumer", "consommateur Kafka")):
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    print(f"Prometheus scrappe {len(addresses)} Pods {label} séparément.")
'

  log "Attente du scrape Prometheus des cinq événements Kafka"
  local observed="false"
  local metrics_response
  for attempt in {1..30}; do
    metrics_response="$(curl --fail --silent --show-error --get --data-urlencode 'query=sum(pme_order_events_processed_total{job="kafka-order-audit-consumer"})' "http://127.0.0.1:9090/api/v1/query" 2>/dev/null || true)"
    if printf '%s' "$metrics_response" | python3 -c '
import json, sys
rows = json.load(sys.stdin).get("data", {}).get("result", [])
value = sum((float(row["value"][1]) for row in rows), 0.0)
if value < 5:
    raise SystemExit(1)
' >/dev/null 2>&1; then
      observed="true"
      break
    fi
    sleep 2
  done
  [[ "$observed" == "true" ]] || die "Prometheus n'a pas observé les cinq événements traités par Kafka sur l'ensemble des Pods."

  if [[ -n "${CODESPACE_NAME-}" ]]; then
    command -v uv >/dev/null 2>&1 || die "uv est requis dans Codespaces pour exécuter le scénario de refus Keycloak et vérifier Grafana."
    local keycloak_password grafana_password keycloak_public_url
    keycloak_password="$(python3 - "$ROOT_DIR/.local/k8s-demo-secrets.env" KEYCLOAK_ADMIN_PASSWORD <<'PY'
import sys
from pathlib import Path
values = dict(line.split("=", 1) for line in Path(sys.argv[1]).read_text().splitlines() if "=" in line)
print(values.get(sys.argv[2], ""))
PY
)"
    grafana_password="$(python3 - "$ROOT_DIR/.local/k8s-demo-secrets.env" GRAFANA_ADMIN_PASSWORD <<'PY'
import sys
from pathlib import Path
values = dict(line.split("=", 1) for line in Path(sys.argv[1]).read_text().splitlines() if "=" in line)
print(values.get(sys.argv[2], ""))
PY
)"
    [[ -n "$keycloak_password" && -n "$grafana_password" ]] || die "Les secrets Keycloak/Grafana sont absents du fichier local."

    # L'émetteur OIDC doit être l'URL publique réellement publiée par le ConfigMap :
    # HTTPS via le domaine de transfert Codespaces, HTTP localhost en exécution locale.
    # Les opérations d'administration restent sur le port-forward interne.
    keycloak_public_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}')"
    public_frontend_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.FRONTEND_PUBLIC_URL}')"
    public_api_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.API_PUBLIC_URL}')"
    case "$keycloak_public_url" in
      http://*|https://*) ;;
      *) die "URL OIDC publique absente ou invalide dans le ConfigMap pme-public-urls." ;;
    esac

    log "URL OIDC publique détectée pour la sonde : $keycloak_public_url"
    log "Simulation d'une authentification refusée et d'un accès API anonyme"
    KEYCLOAK_ADMIN_PASSWORD="$keycloak_password" \
      PME_EDGE_PORT="$EDGE_LOCAL_PORT" \
      FRONTEND_PUBLIC_URL="$public_frontend_url" \
      API_PUBLIC_URL="$public_api_url" \
      KEYCLOAK_PUBLIC_URL="$keycloak_public_url" \
      KEYCLOAK_INTERNAL_URL="http://127.0.0.1:8081" \
      API_BASE_URL="http://127.0.0.1:8000" \
      PROMETHEUS_URL="http://127.0.0.1:9090" \
      PYTHONPATH="$ROOT_DIR/backend${PYTHONPATH:+:$PYTHONPATH}" \
      uv run --project backend --locked --extra dev python scripts/simulate_keycloak_failed_login.py

    log "Validation des dashboards et requêtes PromQL depuis Grafana"
    GRAFANA_ADMIN_PASSWORD="$grafana_password" \
      GRAFANA_URL="http://127.0.0.1:3000" \
      PROMETHEUS_URL="http://127.0.0.1:9090" \
      uv run --project backend --locked --extra dev python scripts/check_observability_stack.py
  else
    log "Trafic API et événements Kafka préchargés ; la simulation Keycloak/Grafana complète s'exécute dans le Codespace."
  fi
}

print_urls() {
  local frontend keycloak api grafana prometheus
  if [[ -n "${CODESPACE_NAME-}" && -n "${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN-}" ]]; then
    local domain="$GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"
    frontend="https://$CODESPACE_NAME-${EDGE_LOCAL_PORT}.$domain"
    keycloak="https://$CODESPACE_NAME-8081.$domain"
    api="https://$CODESPACE_NAME-8000.$domain"
    grafana="https://$CODESPACE_NAME-3000.$domain"
    prometheus="https://$CODESPACE_NAME-9090.$domain"
  else
    frontend="http://localhost:${EDGE_LOCAL_PORT}"
    keycloak="http://localhost:8081"
    api="http://localhost:8000"
    grafana="http://localhost:3000"
    prometheus="http://localhost:9090"
  fi

  printf '\n=== La Petite Maison de l’Épouvante — laboratoire Kubernetes ===\n'
  printf 'Boutique / entrée Traefik : %s\n' "$frontend"
  printf 'OIDC public (realm pme)   : %s/realms/pme\n' "$frontend"
  printf 'Console Keycloak (privée) : %s/admin/\n' "$keycloak"
  printf 'API publique              : %s/api\n' "$frontend"
  printf 'API directe (privée)      : %s/health\n' "$api"
  printf 'Grafana     : %s (compte admin)\n' "$grafana"
  printf 'Prometheus  : %s\n' "$prometheus"
  printf 'Secrets     : %s/.local/k8s-demo-secrets.env\n' "$ROOT_DIR"
  printf 'Compte client : client-demo (rôle customer)\n'
  printf 'Compte admin métier : admin-demo (rôles customer, admin)\n'
  printf '%s\n' "Comptes métier : grep -E '^(PME_CUSTOMER_PASSWORD|PME_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env"
  printf '%s\n' "Admin Keycloak/Grafana : grep -E '^(KEYCLOAK_ADMIN_PASSWORD|GRAFANA_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env"
  printf 'Logs        : %s\n' "$LOG_DIR"
  printf '\nLes ports Codespaces restent privés par défaut.\n'
  printf 'Pour arrêter les accès et mettre le cluster en pause : bash scripts/k8s-demo.sh stop\n'
}

run_status() {
  ensure_kubectl
  check_selected_context
  log "Contexte Kubernetes : $TARGET_CONTEXT"
  kube get nodes -o wide -L pme.io/role -L topology.kubernetes.io/zone
  kube -n "$NAMESPACE" get pods -o wide
  kube -n "$NAMESPACE" get jobs
}

run_stop() {
  log "Arrêt des port-forward locaux"
  stop_forwards

  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    if [[ -x "$K3D_BIN" ]] && cluster_exists; then
      "$K3D_BIN" cluster stop "$CLUSTER_NAME"
      log "Cluster k3d arrêté. Les données du cluster ne sont pas supprimées."
    else
      log "Aucun cluster k3d $CLUSTER_NAME à arrêter."
    fi
  else
    log "Cluster $TARGET_CONTEXT laissé intact (contexte externe au cluster k3d PME)."
  fi
}

run_up() {
  ensure_kubectl
  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    ensure_cluster
  else
    check_selected_context
    verify_custom_worker_nodes
    log "Réutilisation du cluster local existant : $TARGET_CONTEXT"
  fi

  kube get nodes --request-timeout=30s >/dev/null || die "Le cluster $TARGET_CONTEXT ne répond pas."
  wait_for_traefik_addon
  build_local_application_images
  PATH="$TOOL_BIN:$PATH" PME_EDGE_PORT="$EDGE_LOCAL_PORT" KUBE_CONTEXT="$TARGET_CONTEXT" bash "$ROOT_DIR/scripts/bootstrap-k8s-demo.sh"

  log "Suppression des anciens Jobs ponctuels (migrations et provisionnement idempotents)"
  kube -n "$NAMESPACE" delete job \
    pme-db-migrate \
    pme-keycloak-client-config \
    pme-keycloak-demo-users \
    pme-kafka-init \
    pme-postgres-exporter-init \
    --ignore-not-found

  log "Déploiement Kustomize dans le namespace $NAMESPACE"
  kube apply -k deploy/k8s/overlays/demo

  # Les images locales gardent des tags stables : forcer un nouveau PodTemplate
  # garantit que les Pods réutilisent bien les images fraîchement importées.
  # Tous les processus backend utilisent la même image API (API et workers).
  # Prometheus monte sa configuration avec subPath et doit aussi redémarrer.
  log "Redémarrage contrôlé de Keycloak, de l'API, du frontend, des workers et de Prometheus"
  for deployment in api frontend outbox-relay order-audit-consumer prometheus; do
    kube -n "$NAMESPACE" rollout restart "deployment/$deployment"
  done
  kube -n "$NAMESPACE" rollout restart statefulset/keycloak

  log "Attente de PostgreSQL, Keycloak et Kafka"
  kube -n "$NAMESPACE" rollout status statefulset/postgres --timeout=300s
  kube -n "$NAMESPACE" rollout status statefulset/keycloak --timeout=360s
  kube -n "$NAMESPACE" rollout status statefulset/kafka --timeout=360s

  log "Attente de l'initialisation du compte de métriques PostgreSQL"
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-postgres-exporter-init --timeout=600s

  log "Attente des migrations, de la configuration OIDC et des topics Kafka"
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-db-migrate --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-keycloak-client-config --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-keycloak-demo-users --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-kafka-init --timeout=600s

  log "Attente de l'API, des workers et de la supervision"
  for deployment in api frontend outbox-relay order-audit-consumer postgres-exporter prometheus grafana; do
    kube -n "$NAMESPACE" rollout status "deployment/$deployment" --timeout=360s
  done

  log "Création idempotente des données de démonstration"
  kube -n "$NAMESPACE" exec deployment/api -- python -m app.seed_demo

  local bind_notice
  bind_notice="127.0.0.1"
  if [[ -n "${CODESPACE_NAME-}" ]]; then
    bind_notice="0.0.0.0 (port-forward Codespaces)"
  fi
  log "Démarrage des port-forward sur $bind_notice"
  start_port_forward edge traefik "$EDGE_LOCAL_PORT" 80 kube-system
  start_port_forward keycloak keycloak 8081 8080
  start_port_forward api api 8000 8000
  start_port_forward grafana grafana 3000 3000
  start_port_forward prometheus prometheus 9090 9090

  log "Contrôles HTTP et vérification du catalogue"
  wait_http "http://127.0.0.1:8000/ready"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/runtime-config.js"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/healthz"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/realms/pme/.well-known/openid-configuration"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html"
  wait_http "http://127.0.0.1:3000/api/health"
  wait_http "http://127.0.0.1:9090/-/ready"

  log "Vérification de l'entrée Traefik, des en-têtes et des refus d'accès"
  public_oidc_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}')"
  public_frontend_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls -o jsonpath='{.data.FRONTEND_PUBLIC_URL}')"
  verify_frontend_static_assets "$public_oidc_url" "$public_frontend_url"
  edge_discovery="$(curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/realms/pme/.well-known/openid-configuration")"
  printf '%s' "$edge_discovery" | python3 -c 'import json,sys; d=json.load(sys.stdin); expected=sys.argv[1]+"/realms/pme"; assert d.get("issuer")==expected, f"Issuer OIDC inattendu : {d.get(chr(105)+chr(115)+chr(115)+chr(117)+chr(101)+chr(114))!r}, attendu {expected!r}"; print("Issuer OIDC public confirmé derrière Traefik.")' "$public_oidc_url"
  edge_headers="$(curl --silent --show-error --head "http://127.0.0.1:${EDGE_LOCAL_PORT}/")"
  silent_sso_headers="$(curl --silent --show-error --head "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html")"
  printf '%s' "$silent_sso_headers" | grep -iq '^X-Frame-Options: SAMEORIGIN' || die "Le callback OIDC silencieux doit autoriser uniquement l'intégration same-origin."
  printf '%s' "$silent_sso_headers" | grep -iq '^X-Content-Type-Options: nosniff' || die "L'en-tête nosniff est absent du callback OIDC silencieux."
  printf '%s' "$silent_sso_headers" | grep -Fiq "Content-Security-Policy: default-src 'none'; script-src 'unsafe-inline'; frame-ancestors 'self'; base-uri 'none'" || die "La CSP restrictive du callback OIDC silencieux est absente."
  curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html" | grep -Fq 'parent.postMessage(location.href, location.origin)' || die "Le callback OIDC silencieux servi par le frontend est incomplet."
  for header in "Strict-Transport-Security:" "X-Content-Type-Options: nosniff" "X-Frame-Options: DENY" "Referrer-Policy: strict-origin-when-cross-origin"; do
    printf '%s' "$edge_headers" | grep -iq "$header" || die "En-tête de sécurité absent de la réponse Traefik : $header"
  done
  api_denial="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/auth/me" || true)"
  [[ "$api_denial" == "401" ]] || die "La route API via Traefik devait refuser l'accès anonyme avec HTTP 401, reçu $api_denial."
  admin_denial="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/admin/products?limit=100" || true)"
  [[ "$admin_denial" == "401" ]] || die "La route administrative API devait refuser l'accès anonyme avec HTTP 401, reçu $admin_denial."
  admin_console_code="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/admin/realms/master" || true)"
  [[ "$admin_console_code" == "404" ]] || die "Le chemin Keycloak /admin doit rester non routé par Traefik (HTTP 404 attendu, reçu $admin_console_code)."
  log "Traefik : OIDC public, API protégée (401), console Keycloak non routée et en-têtes de sécurité confirmés."

  log "Vérification des cibles Prometheus, de PostgreSQL et des alertes"
  local targets_json query_json rules_json
  local prometheus_ready="false"
  for attempt in {1..30}; do
    targets_json="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/targets?state=active" 2>/dev/null || true)"
    if [[ -n "$targets_json" ]] && printf '%s' "$targets_json" | python3 -c '
import json, sys
data = json.load(sys.stdin)["data"]["activeTargets"]
expected = {"fastapi", "postgres", "keycloak", "kafka-order-audit-consumer"}
states = {target["labels"].get("job"): target["health"] for target in data}
missing = expected - set(states)
down = {name: states.get(name) for name in expected if states.get(name) != "up"}
if missing or down:
    raise SystemExit(f"Cibles manquantes={sorted(missing)}, indisponibles={down}")
' >/dev/null 2>&1; then
      query_json="$(curl --fail --silent --show-error --get --data-urlencode 'query=pg_up' "http://127.0.0.1:9090/api/v1/query" 2>/dev/null || true)"
      if [[ -n "$query_json" ]] && printf '%s' "$query_json" | python3 -c '
import json, sys
results = json.load(sys.stdin).get("data", {}).get("result", [])
values = [
    float(item["value"][1])
    for item in results
    if isinstance(item.get("value"), list) and len(item["value"]) == 2
]
if not any(value == 1.0 for value in values):
    raise SystemExit("La métrique pg_up ne confirme pas une connexion PostgreSQL valide.")
' >/dev/null 2>&1; then
        rules_json="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/rules?type=alert" 2>/dev/null || true)"
        if [[ -n "$rules_json" ]] && printf '%s' "$rules_json" | python3 -c '
import json, sys
groups = json.load(sys.stdin).get("data", {}).get("groups", [])
names = {rule.get("name") for group in groups for rule in group.get("rules", [])}
required = {"PmeScrapeTargetDown", "PmePostgresUnavailable", "PmeKafkaOrderConsumerDeadLettered"}
missing = required - names
if missing:
    raise SystemExit(f"Règles Prometheus absentes : {sorted(missing)}")
' >/dev/null 2>&1; then
          prometheus_ready="true"
          break
        fi
      fi
    fi
    sleep 2
  done
  [[ "$prometheus_ready" == "true" ]] || die "Prometheus n'a pas rendu UP les quatre cibles, confirmé pg_up=1 et chargé les alertes dans les 60 secondes."
  log "Prometheus : 4 cibles métier UP, PostgreSQL joignable et règles d'alerte chargées."

  local keycloak_code
  keycloak_code="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:8081/realms/pme/.well-known/openid-configuration" || true)"
  case "$keycloak_code" in
    200|301|302|303|307|308) log "Endpoint OIDC Keycloak joignable (HTTP $keycloak_code)" ;;
    *) die "Endpoint OIDC Keycloak non disponible (HTTP $keycloak_code)." ;;
  esac

  verify_catalogue_and_stock
  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    seed_observability_metrics
  log "Vérification finale de la topologie, du quorum etcd et du placement des workloads"
    validate_lab_topology --namespace "$NAMESPACE"
  fi
  kube -n "$NAMESPACE" get pods -o wide
  print_urls
}

case "$ACTION" in
  status)
    run_status
    ;;
  stop)
    run_stop
    ;;
  up)
    trap 'rc=$?; if [[ "$rc" -ne 0 ]]; then echo; echo "Le déploiement a échoué. Diagnostic Kubernetes :" >&2; show_diagnostics >&2; fi' EXIT
    run_up
    trap - EXIT
    ;;
esac
\n' != *

label_local_cluster_nodes() {
  local index zone node
  for ((index = 0; index < K3D_SERVERS; index++)); do
    node="k3d-${CLUSTER_NAME}-server-${index}"
    zone="lab-zone-$((index + 1))"
    kube label node "$node" \
      pme.io/role=control-plane \
      topology.kubernetes.io/zone="$zone" --overwrite
  done

  for ((index = 0; index < K3D_AGENTS; index++)); do
    node="k3d-${CLUSTER_NAME}-agent-${index}"
    zone="lab-zone-$((index % 3 + 1))"
    kube label node "$node" \
      pme.io/role=worker \
      topology.kubernetes.io/zone="$zone" --overwrite
  done
}

validate_lab_topology() {
  PATH="$TOOL_BIN:$PATH" python3 "$ROOT_DIR/scripts/check_k3d_lab_topology.py" \
    --context "$TARGET_CONTEXT" \
    --expected-servers "$K3D_SERVERS" \
    --expected-agents "$K3D_AGENTS" "$@"
}

verify_custom_worker_nodes() {
  local workers
  workers="$(kube get nodes -l pme.io/role=worker -o name)"
  [[ -n "$workers" ]] || die "Le contexte local personnalisé doit avoir au moins un nœud portant pme.io/role=worker avant d'utiliser l'overlay de démonstration."
}

cluster_exists() {
  "$K3D_BIN" cluster list 2>/dev/null | awk -v cluster="$CLUSTER_NAME" '$1 == cluster { found=1 } END { exit !found }'
}

ensure_cluster() {
  ensure_k3d
  command -v docker >/dev/null 2>&1 || die "Docker CLI introuvable dans ce Codespace."
  docker info >/dev/null 2>&1 || die "Le moteur Docker n'est pas disponible. Vérifie que le Codespace a bien son moteur Docker."

  if cluster_exists; then
    log "Réutilisation du cluster K3d unique $CLUSTER_NAME"
    "$K3D_BIN" cluster start "$CLUSTER_NAME"
  else
    log "Création du cluster K3d $CLUSTER_NAME : $K3D_SERVERS serveurs etcd + $K3D_AGENTS agents"
    "$K3D_BIN" cluster create "$CLUSTER_NAME" \
      --image "$K3S_IMAGE" \
      --servers "$K3D_SERVERS" \
      --agents "$K3D_AGENTS" \
      --subnet auto \
      --wait --timeout 600s \
      --kubeconfig-update-default --kubeconfig-switch-context=false
  fi

  "$K3D_BIN" kubeconfig merge "$CLUSTER_NAME" --kubeconfig-merge-default --kubeconfig-switch-context=false >/dev/null
  kube config get-contexts -o name | grep -Fxq "$TARGET_CONTEXT" || die "Le contexte $TARGET_CONTEXT n'a pas été créé dans kubeconfig."

  verify_local_cluster_shape
  label_local_cluster_nodes
  validate_lab_topology
}

check_selected_context() {
  if [[ "$CUSTOM_CONTEXT" == "true" ]]; then
    ensure_kubectl
    kube config get-contexts -o name | grep -Fxq "$TARGET_CONTEXT" || die "Le contexte local $TARGET_CONTEXT n'existe pas dans kubeconfig."
  fi
}

stop_one_forward() {
  local name="$1" pid_file pid command_line
  pid_file="$PID_DIR/$name.pid"
  [[ -f "$pid_file" ]] || return 0
  pid="$(cat "$pid_file" 2>/dev/null || true)"

  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    command_line="$(ps -p "$pid" -o args= 2>/dev/null || true)"
    if [[ "$command_line" == *"port-forward"* ]]; then
      kill "$pid" 2>/dev/null || true
      for _ in {1..5}; do
        kill -0 "$pid" 2>/dev/null || break
        sleep 1
      done
      kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
    fi
  fi
  rm -f "$pid_file"
}

stop_forwards() {
  for name in edge frontend keycloak api grafana prometheus; do
    stop_one_forward "$name"
  done
}

show_diagnostics() {
  echo
  echo "État des nœuds :"
  kube get nodes -o wide 2>/dev/null || true

  echo
  echo "URL OIDC publique configurée (aucun secret affiché) :"
  kube -n "$NAMESPACE" get configmap pme-public-urls \
    -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}' 2>/dev/null || true
  echo

  echo
  echo "État des Pods et des Jobs dans $NAMESPACE :"
  kube -n "$NAMESPACE" get pods -o wide 2>/dev/null || true
  kube -n "$NAMESPACE" get jobs 2>/dev/null || true

  echo
  echo "Derniers événements Kubernetes :"
  kube -n "$NAMESPACE" get events --sort-by=.lastTimestamp 2>/dev/null | tail -n 30 || true

  echo
  echo "Journaux ciblés (frontend, Keycloak, API, Prometheus, Traefik) :"
  kube -n "$NAMESPACE" logs deployment/frontend --all-containers=true --tail=80 2>/dev/null || true
  kube -n "$NAMESPACE" logs statefulset/keycloak --all-containers=true --tail=40 2>/dev/null || true
  kube -n "$NAMESPACE" logs deployment/api --all-containers=true --tail=40 2>/dev/null || true
  kube -n "$NAMESPACE" logs deployment/prometheus --all-containers=true --tail=40 2>/dev/null || true
  kube -n kube-system logs deployment/traefik --all-containers=true --tail=40 2>/dev/null || true

  echo
  echo "Journaux des port-forward locaux :"
  local forward_log
  for forward_log in edge keycloak api prometheus grafana; do
    if [[ -f "$LOG_DIR/$forward_log.log" ]]; then
      echo "--- $forward_log ---"
      tail -n 20 "$LOG_DIR/$forward_log.log" 2>/dev/null || true
    fi
  done

  if [[ "$TARGET_CONTEXT" == "$DEFAULT_CONTEXT" ]] && command -v docker >/dev/null 2>&1; then
    echo
    echo "Vérification containerd sur les nœuds K3d :"
    local node
    while IFS= read -r node; do
      if docker exec "$node" /bin/ctr \
        --address /run/k3s/containerd/containerd.sock version 2>&1; then
        echo "containerd OK : $node"
      else
        echo "containerd indisponible : $node"
      fi
    done < <(k3d_expected_nodes)
  fi
}

start_port_forward() {
  local name="$1" service="$2" local_port="$3" target_port="$4" namespace="${5:-$NAMESPACE}" pid_file log_file bind_address pid command_line
  pid_file="$PID_DIR/$name.pid"
  log_file="$LOG_DIR/$name.log"

  stop_one_forward "$name"

  if python3 - "$local_port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
  then
    die "Le port local $local_port est déjà utilisé. Arrête le service qui l'occupe, puis relance le script."
  fi

  bind_address="127.0.0.1"
  if [[ -n "${CODESPACE_NAME-}" ]]; then
    bind_address="0.0.0.0"
  fi

  log "Ouverture du port-forward $service : $local_port -> $target_port"
  nohup "$KUBECTL_BIN" --context "$TARGET_CONTEXT" -n "$namespace" port-forward --address "$bind_address" "svc/$service" "$local_port:$target_port" > "$log_file" 2>&1 < /dev/null &
  pid="$!"
  printf '%s\n' "$pid" > "$pid_file"

  for _ in {1..20}; do
    if ! kill -0 "$pid" 2>/dev/null; then
      cat "$log_file" >&2 || true
      die "Le port-forward $service s'est arrêté prématurément."
    fi
    if python3 - "$local_port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
    then
      return 0
    fi
    sleep 1
  done

  cat "$log_file" >&2 || true
  die "Le port $local_port n'est pas devenu disponible pour $service."
}

wait_for_traefik_addon() {
  local attempt found="false"
  log "Attente de l'installation de l'add-on Traefik par K3s (maximum 5 minutes)"
  for attempt in {1..100}; do
    if kube -n kube-system get deployment traefik >/dev/null 2>&1; then
      found="true"
      break
    fi
    sleep 3
  done

  [[ "$found" == "true" ]] || {
    kube -n kube-system get pods -o wide >&2 || true
    die "Le Deployment Traefik fourni par K3s n'est pas apparu dans kube-system après 5 minutes."
  }

  kube -n kube-system rollout status deployment/traefik --timeout=300s
  kube wait --for=condition=Established crd/middlewares.traefik.io --timeout=120s
  log "Traefik est prêt et ses CRD Middleware sont établies."
}

wait_http() {
  local url="$1"
  for _ in {1..40}; do
    if curl --connect-timeout 3 --max-time 8 --fail --silent "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  die "Le service ne répond pas sur $url."
}

k3d_expected_nodes() {
  local index
  for ((index = 0; index < K3D_SERVERS; index++)); do
    printf 'k3d-%s-server-%s\n' "$CLUSTER_NAME" "$index"
  done
  for ((index = 0; index < K3D_AGENTS; index++)); do
    printf 'k3d-%s-agent-%s\n' "$CLUSTER_NAME" "$index"
  done
}

wait_for_k3d_containerd() {
  local attempt node all_ready
  log "Vérification de containerd sur les $((K3D_SERVERS + K3D_AGENTS)) nœuds K3d"
  for attempt in {1..30}; do
    all_ready="true"
    while IFS= read -r node; do
      if ! docker exec "$node" /bin/ctr \
        --address /run/k3s/containerd/containerd.sock version >/dev/null 2>&1; then
        all_ready="false"
        break
      fi
    done < <(k3d_expected_nodes)

    if [[ "$all_ready" == "true" ]]; then
      log "Containerd répond sur tous les nœuds K3d."
      return 0
    fi
    sleep 2
  done

  echo "ERREUR : containerd ne répond pas sur tous les nœuds après 60 secondes." >&2
  while IFS= read -r node; do
    if docker inspect "$node" >/dev/null 2>&1; then
      docker exec "$node" sh -c 'ps | grep "[c]ontainerd" || true' >&2 || true
    else
      echo "Nœud Docker absent : $node" >&2
    fi
  done < <(k3d_expected_nodes)
  return 1
}

verify_k3d_images_on_all_nodes() {
  local node images image
  while IFS= read -r node; do
    images="$(docker exec "$node" /bin/ctr \
      --address /run/k3s/containerd/containerd.sock \
      --namespace k8s.io images ls 2>&1)" || {
      echo "ERREUR : impossible de lire les images sur $node : $images" >&2
      return 1
    }

    for image in "$API_IMAGE" "$FRONTEND_IMAGE"; do
      if ! grep -Fq "$image" <<< "$images"; then
        echo "ERREUR : image absente sur $node : $image" >&2
        return 1
      fi
    done
    echo "Images API et frontend présentes sur $node."
  done < <(k3d_expected_nodes)
}

import_k3d_images_with_retry() {
  local attempt
  for attempt in 1 2 3; do
    log "Import des images dans K3d (tentative $attempt/3)"
    if "$K3D_BIN" image import --cluster "$CLUSTER_NAME" "$API_IMAGE" "$FRONTEND_IMAGE"; then
      if verify_k3d_images_on_all_nodes; then
        log "Les deux images sont vérifiées sur tous les nœuds K3d."
        return 0
      fi
    else
      echo "L'import K3d a échoué à la tentative $attempt/3." >&2
    fi

    if [[ "$attempt" -lt 3 ]]; then
      log "Attente du runtime containerd avant une nouvelle tentative d'import"
      wait_for_k3d_containerd || true
      sleep "$((attempt * 3))"
    fi
  done

  echo "ERREUR : les images API/frontend n'ont pas pu être importées et vérifiées sur les $((K3D_SERVERS + K3D_AGENTS)) nœuds." >&2
  return 1
}

build_local_application_images() {
  command -v docker >/dev/null 2>&1 || die "Docker est requis pour construire les images locales du projet."
  # Le laboratoire doit tester les images du commit courant, jamais une image distante potentiellement obsolète.
  log "Construction des images API et frontend depuis la branche courante"
  docker build --tag "$API_IMAGE" --file backend/Dockerfile backend
  log "Compilation du frontend statique pour K3d (Vite n'est pas exposé en mode développement)"
  docker build --tag "$FRONTEND_IMAGE" --file frontend/Dockerfile.k8s frontend

  case "$TARGET_CONTEXT" in
    k3d-*)
      [[ -x "$K3D_BIN" ]] || die "Le binaire k3d local est introuvable pour importer les images."
      if [[ "${TARGET_CONTEXT#k3d-}" == "$CLUSTER_NAME" ]]; then
        wait_for_k3d_containerd || die "Containerd n'est pas prêt sur tous les nœuds K3d."
        import_k3d_images_with_retry || die "Échec de l'import vérifié des images K3d."
      else
        "$K3D_BIN" image import --cluster "${TARGET_CONTEXT#k3d-}" "$API_IMAGE" "$FRONTEND_IMAGE"
      fi
      ;;
    kind-*)
      command -v kind >/dev/null 2>&1 || die "kind est requis pour importer les images dans $TARGET_CONTEXT."
      kind load docker-image "$API_IMAGE" "$FRONTEND_IMAGE" --name "${TARGET_CONTEXT#kind-}"
      ;;
    minikube)
      command -v minikube >/dev/null 2>&1 || die "minikube est requis pour importer les images."
      minikube image load "$API_IMAGE"
      minikube image load "$FRONTEND_IMAGE"
      ;;
    *)
      die "Import d'images locales non pris en charge pour le contexte $TARGET_CONTEXT."
      ;;
  esac
  log "Images locales importées : API et frontend issus du code de cette branche."
}

verify_catalogue_and_stock() {
  local products stores paris_id product_id availability
  products="$(curl --fail --silent --show-error "http://127.0.0.1:8000/products")"
  stores="$(curl --fail --silent --show-error "http://127.0.0.1:8000/stores")"

  printf '%s' "$products" | python3 -c 'import json,sys; p=json.load(sys.stdin); expected={f"PME-DEMO-{i:03d}" for i in range(1,7)}; actual={x.get("sku") for x in p}; assert len(p)==6 and actual==expected, f"Catalogue inattendu : {p!r}"; print("Catalogue API : six ouvrages vérifiés.")'
  printf '%s' "$stores" | python3 -c 'import json,sys; s=json.load(sys.stdin); assert len(s)==2 and any(x.get("code")=="DEMO-PARIS" for x in s), f"Magasins inattendus : {s!r}"; print("Magasins : Paris et Lyon vérifiés.")'

  paris_id="$(printf '%s' "$stores" | python3 -c 'import json,sys; print(next(x["id"] for x in json.load(sys.stdin) if x["code"]=="DEMO-PARIS"))')"
  product_id="$(printf '%s' "$products" | python3 -c 'import json,sys; print(next(x["id"] for x in json.load(sys.stdin) if x["sku"]=="PME-DEMO-001"))')"
  availability="$(curl --fail --silent --show-error "http://127.0.0.1:8000/stores/$paris_id/products/$product_id/availability")"
  printf '%s' "$availability" | python3 -c 'import json,sys; a=json.load(sys.stdin); q=a.get("quantity"); assert isinstance(q,int) and q>=0 and a.get("available") is (q>0), f"Disponibilité incohérente : {a!r}"; print("Disponibilité vérifiée (stock Paris : %s, disponible=%s)." % (q, a.get("available")))'

  curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/products" | python3 -c 'import json,sys; p=json.load(sys.stdin); expected={f"PME-DEMO-{i:03d}" for i in range(1,7)}; actual={x.get("sku") for x in p}; assert len(p)==6 and actual==expected, f"Proxy frontend inattendu : {p!r}"; print("Proxy frontend : six produits vérifiés.")'
}

verify_frontend_static_assets() {
  local expected_keycloak_url="$1"
  local expected_frontend_url="$2"
  log "Vérification des fichiers React compilés servis à travers Traefik"
  python3 - "$EDGE_LOCAL_PORT" "$expected_keycloak_url" "$expected_frontend_url" <<'PY'
from html.parser import HTMLParser
from urllib.request import urlopen
import sys

port, expected_keycloak, expected_frontend = sys.argv[1:]
base = f"http://127.0.0.1:{port}"

class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.javascript = []
        self.stylesheets = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "script" and attrs.get("src"):
            self.javascript.append(attrs["src"])
        if tag == "link" and "stylesheet" in attrs.get("rel", "").split():
            if attrs.get("href"):
                self.stylesheets.append(attrs["href"])

with urlopen(base + "/", timeout=10) as response:
    html = response.read().decode("utf-8")
    assert response.status == 200
    assert 'id="root"' in html, "Le point de montage React est absent."
    assert "/src/main.jsx" not in html, "Le frontend servi est encore le serveur Vite de développement."
    assert "/@vite/client" not in html and "/@fs/" not in html, "Un chemin interne Vite est encore publié."

parser = Assets()
parser.feed(html)
javascript = [item for item in parser.javascript if item.startswith("/assets/") and item.endswith(".js")]
stylesheets = [item for item in parser.stylesheets if item.startswith("/assets/") and item.endswith(".css")]
assert javascript, f"Aucun bundle JavaScript compilé trouvé dans index.html : {parser.javascript!r}"

for asset in javascript + stylesheets:
    with urlopen(base + asset, timeout=10) as response:
        payload = response.read()
        content_type = response.headers.get("Content-Type", "").lower()
        assert response.status == 200 and payload, f"Asset vide ou inaccessible : {asset}"
        if asset.endswith(".js"):
            assert "javascript" in content_type, f"Mauvais Content-Type pour {asset}: {content_type}"
            assert b"/@fs/" not in payload, f"Bundle de développement Vite détecté dans {asset}"
        else:
            assert "text/css" in content_type, f"Mauvais Content-Type pour {asset}: {content_type}"

with urlopen(base + "/runtime-config.js", timeout=10) as response:
    runtime_config = response.read().decode("utf-8")
    assert response.status == 200
    assert expected_keycloak in runtime_config, "URL Keycloak runtime différente du ConfigMap."
    assert expected_frontend in runtime_config, "Origine frontend runtime différente du ConfigMap."
    assert '"/api"' in runtime_config, "Base URL de l'API runtime absente."

with urlopen(base + "/healthz", timeout=10) as response:
    assert response.status == 200 and response.read().strip() == b"ok"

print(f"Frontend statique vérifié : {len(javascript)} bundle(s) JS, {len(stylesheets)} feuille(s) CSS, runtime OIDC/API cohérent.")
PY
}

seed_observability_metrics() {
  log "Génération d'un trafic de lecture contrôlé pour les graphiques API"
  for request in {1..30}; do
    curl --fail --silent --show-error "http://127.0.0.1:8000/products" >/dev/null
    curl --fail --silent --show-error "http://127.0.0.1:8000/stores" >/dev/null
  done

  log "Publication de cinq événements de commande via la Transactional Outbox"
  local event_id
  for event in {1..5}; do
    event_id="$(kube -n "$NAMESPACE" exec deployment/api -- python -m app.ops.kafka_outbox_smoke seed | tail -n 1)"
    [[ "$event_id" =~ ^[0-9a-fA-F-]{36}$ ]] || die "L'outil Outbox n'a pas retourné un identifiant d'événement valide."
    kube -n "$NAMESPACE" exec deployment/api -- python -m app.ops.kafka_outbox_smoke verify "$event_id"
  done

  log "Vérification de la découverte de chaque Pod API et consommateur Kafka"
  local targets_response discovery_ready="false"
  for attempt in {1..30}; do
    targets_response="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/targets?state=active" 2>/dev/null || true)"
    if printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
expected = {
    "fastapi": "API",
    "kafka-order-audit-consumer": "consommateur Kafka",
}
for job, label in expected.items():
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    if len(addresses) < 2:
        raise SystemExit(
            f"Prometheus doit scrapper chaque Pod {label} : "
            f"{len(addresses)} cible(s) UP trouvée(s)."
        )
    print(f"Prometheus scrappe {len(addresses)} Pods {label} séparément.")
' >/dev/null 2>&1; then
      discovery_ready="true"
      break
    fi
    sleep 2
  done
  [[ "$discovery_ready" == "true" ]] || {
    printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
for job, label in (("fastapi", "API"), ("kafka-order-audit-consumer", "consommateur Kafka")):
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    print(f"{label} : {len(addresses)} cible(s) Prometheus UP.")
' 2>/dev/null || true
    die "Prometheus n'a pas découvert séparément les deux réplicas API et les deux consommateurs Kafka après 60 secondes."
  }
  printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
for job, label in (("fastapi", "API"), ("kafka-order-audit-consumer", "consommateur Kafka")):
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    print(f"Prometheus scrappe {len(addresses)} Pods {label} séparément.")
'

  log "Attente du scrape Prometheus des cinq événements Kafka"
  local observed="false"
  local metrics_response
  for attempt in {1..30}; do
    metrics_response="$(curl --fail --silent --show-error --get --data-urlencode 'query=sum(pme_order_events_processed_total{job="kafka-order-audit-consumer"})' "http://127.0.0.1:9090/api/v1/query" 2>/dev/null || true)"
    if printf '%s' "$metrics_response" | python3 -c '
import json, sys
rows = json.load(sys.stdin).get("data", {}).get("result", [])
value = sum((float(row["value"][1]) for row in rows), 0.0)
if value < 5:
    raise SystemExit(1)
' >/dev/null 2>&1; then
      observed="true"
      break
    fi
    sleep 2
  done
  [[ "$observed" == "true" ]] || die "Prometheus n'a pas observé les cinq événements traités par Kafka sur l'ensemble des Pods."

  if [[ -n "${CODESPACE_NAME-}" ]]; then
    command -v uv >/dev/null 2>&1 || die "uv est requis dans Codespaces pour exécuter le scénario de refus Keycloak et vérifier Grafana."
    local keycloak_password grafana_password keycloak_public_url
    keycloak_password="$(python3 - "$ROOT_DIR/.local/k8s-demo-secrets.env" KEYCLOAK_ADMIN_PASSWORD <<'PY'
import sys
from pathlib import Path
values = dict(line.split("=", 1) for line in Path(sys.argv[1]).read_text().splitlines() if "=" in line)
print(values.get(sys.argv[2], ""))
PY
)"
    grafana_password="$(python3 - "$ROOT_DIR/.local/k8s-demo-secrets.env" GRAFANA_ADMIN_PASSWORD <<'PY'
import sys
from pathlib import Path
values = dict(line.split("=", 1) for line in Path(sys.argv[1]).read_text().splitlines() if "=" in line)
print(values.get(sys.argv[2], ""))
PY
)"
    [[ -n "$keycloak_password" && -n "$grafana_password" ]] || die "Les secrets Keycloak/Grafana sont absents du fichier local."

    # L'émetteur OIDC doit être l'URL publique réellement publiée par le ConfigMap :
    # HTTPS via le domaine de transfert Codespaces, HTTP localhost en exécution locale.
    # Les opérations d'administration restent sur le port-forward interne.
    keycloak_public_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}')"
    public_frontend_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.FRONTEND_PUBLIC_URL}')"
    public_api_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.API_PUBLIC_URL}')"
    case "$keycloak_public_url" in
      http://*|https://*) ;;
      *) die "URL OIDC publique absente ou invalide dans le ConfigMap pme-public-urls." ;;
    esac

    log "URL OIDC publique détectée pour la sonde : $keycloak_public_url"
    log "Simulation d'une authentification refusée et d'un accès API anonyme"
    KEYCLOAK_ADMIN_PASSWORD="$keycloak_password" \
      PME_EDGE_PORT="$EDGE_LOCAL_PORT" \
      FRONTEND_PUBLIC_URL="$public_frontend_url" \
      API_PUBLIC_URL="$public_api_url" \
      KEYCLOAK_PUBLIC_URL="$keycloak_public_url" \
      KEYCLOAK_INTERNAL_URL="http://127.0.0.1:8081" \
      API_BASE_URL="http://127.0.0.1:8000" \
      PROMETHEUS_URL="http://127.0.0.1:9090" \
      PYTHONPATH="$ROOT_DIR/backend${PYTHONPATH:+:$PYTHONPATH}" \
      uv run --project backend --locked --extra dev python scripts/simulate_keycloak_failed_login.py

    log "Validation des dashboards et requêtes PromQL depuis Grafana"
    GRAFANA_ADMIN_PASSWORD="$grafana_password" \
      GRAFANA_URL="http://127.0.0.1:3000" \
      PROMETHEUS_URL="http://127.0.0.1:9090" \
      uv run --project backend --locked --extra dev python scripts/check_observability_stack.py
  else
    log "Trafic API et événements Kafka préchargés ; la simulation Keycloak/Grafana complète s'exécute dans le Codespace."
  fi
}

print_urls() {
  local frontend keycloak api grafana prometheus
  if [[ -n "${CODESPACE_NAME-}" && -n "${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN-}" ]]; then
    local domain="$GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"
    frontend="https://$CODESPACE_NAME-${EDGE_LOCAL_PORT}.$domain"
    keycloak="https://$CODESPACE_NAME-8081.$domain"
    api="https://$CODESPACE_NAME-8000.$domain"
    grafana="https://$CODESPACE_NAME-3000.$domain"
    prometheus="https://$CODESPACE_NAME-9090.$domain"
  else
    frontend="http://localhost:${EDGE_LOCAL_PORT}"
    keycloak="http://localhost:8081"
    api="http://localhost:8000"
    grafana="http://localhost:3000"
    prometheus="http://localhost:9090"
  fi

  printf '\n=== La Petite Maison de l’Épouvante — laboratoire Kubernetes ===\n'
  printf 'Boutique / entrée Traefik : %s\n' "$frontend"
  printf 'OIDC public (realm pme)   : %s/realms/pme\n' "$frontend"
  printf 'Console Keycloak (privée) : %s/admin/\n' "$keycloak"
  printf 'API publique              : %s/api\n' "$frontend"
  printf 'API directe (privée)      : %s/health\n' "$api"
  printf 'Grafana     : %s (compte admin)\n' "$grafana"
  printf 'Prometheus  : %s\n' "$prometheus"
  printf 'Secrets     : %s/.local/k8s-demo-secrets.env\n' "$ROOT_DIR"
  printf 'Compte client : client-demo (rôle customer)\n'
  printf 'Compte admin métier : admin-demo (rôles customer, admin)\n'
  printf '%s\n' "Comptes métier : grep -E '^(PME_CUSTOMER_PASSWORD|PME_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env"
  printf '%s\n' "Admin Keycloak/Grafana : grep -E '^(KEYCLOAK_ADMIN_PASSWORD|GRAFANA_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env"
  printf 'Logs        : %s\n' "$LOG_DIR"
  printf '\nLes ports Codespaces restent privés par défaut.\n'
  printf 'Pour arrêter les accès et mettre le cluster en pause : bash scripts/k8s-demo.sh stop\n'
}

run_status() {
  ensure_kubectl
  check_selected_context
  log "Contexte Kubernetes : $TARGET_CONTEXT"
  kube get nodes -o wide -L pme.io/role -L topology.kubernetes.io/zone
  kube -n "$NAMESPACE" get pods -o wide
  kube -n "$NAMESPACE" get jobs
}

run_stop() {
  log "Arrêt des port-forward locaux"
  stop_forwards

  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    if [[ -x "$K3D_BIN" ]] && cluster_exists; then
      "$K3D_BIN" cluster stop "$CLUSTER_NAME"
      log "Cluster k3d arrêté. Les données du cluster ne sont pas supprimées."
    else
      log "Aucun cluster k3d $CLUSTER_NAME à arrêter."
    fi
  else
    log "Cluster $TARGET_CONTEXT laissé intact (contexte externe au cluster k3d PME)."
  fi
}

run_up() {
  ensure_kubectl
  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    ensure_cluster
  else
    check_selected_context
    verify_custom_worker_nodes
    log "Réutilisation du cluster local existant : $TARGET_CONTEXT"
  fi

  kube get nodes --request-timeout=30s >/dev/null || die "Le cluster $TARGET_CONTEXT ne répond pas."
  wait_for_traefik_addon
  build_local_application_images
  PATH="$TOOL_BIN:$PATH" PME_EDGE_PORT="$EDGE_LOCAL_PORT" KUBE_CONTEXT="$TARGET_CONTEXT" bash "$ROOT_DIR/scripts/bootstrap-k8s-demo.sh"

  log "Suppression des anciens Jobs ponctuels (migrations et provisionnement idempotents)"
  kube -n "$NAMESPACE" delete job \
    pme-db-migrate \
    pme-keycloak-client-config \
    pme-keycloak-demo-users \
    pme-kafka-init \
    pme-postgres-exporter-init \
    --ignore-not-found

  log "Déploiement Kustomize dans le namespace $NAMESPACE"
  kube apply -k deploy/k8s/overlays/demo

  # Les images locales gardent des tags stables : forcer un nouveau PodTemplate
  # garantit que les Pods réutilisent bien les images fraîchement importées.
  # Tous les processus backend utilisent la même image API (API et workers).
  # Prometheus monte sa configuration avec subPath et doit aussi redémarrer.
  log "Redémarrage contrôlé de Keycloak, de l'API, du frontend, des workers et de Prometheus"
  for deployment in api frontend outbox-relay order-audit-consumer prometheus; do
    kube -n "$NAMESPACE" rollout restart "deployment/$deployment"
  done
  kube -n "$NAMESPACE" rollout restart statefulset/keycloak

  log "Attente de PostgreSQL, Keycloak et Kafka"
  kube -n "$NAMESPACE" rollout status statefulset/postgres --timeout=300s
  kube -n "$NAMESPACE" rollout status statefulset/keycloak --timeout=360s
  kube -n "$NAMESPACE" rollout status statefulset/kafka --timeout=360s

  log "Attente de l'initialisation du compte de métriques PostgreSQL"
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-postgres-exporter-init --timeout=600s

  log "Attente des migrations, de la configuration OIDC et des topics Kafka"
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-db-migrate --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-keycloak-client-config --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-keycloak-demo-users --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-kafka-init --timeout=600s

  log "Attente de l'API, des workers et de la supervision"
  for deployment in api frontend outbox-relay order-audit-consumer postgres-exporter prometheus grafana; do
    kube -n "$NAMESPACE" rollout status "deployment/$deployment" --timeout=360s
  done

  log "Création idempotente des données de démonstration"
  kube -n "$NAMESPACE" exec deployment/api -- python -m app.seed_demo

  local bind_notice
  bind_notice="127.0.0.1"
  if [[ -n "${CODESPACE_NAME-}" ]]; then
    bind_notice="0.0.0.0 (port-forward Codespaces)"
  fi
  log "Démarrage des port-forward sur $bind_notice"
  start_port_forward edge traefik "$EDGE_LOCAL_PORT" 80 kube-system
  start_port_forward keycloak keycloak 8081 8080
  start_port_forward api api 8000 8000
  start_port_forward grafana grafana 3000 3000
  start_port_forward prometheus prometheus 9090 9090

  log "Contrôles HTTP et vérification du catalogue"
  wait_http "http://127.0.0.1:8000/ready"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/runtime-config.js"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/healthz"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/realms/pme/.well-known/openid-configuration"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html"
  wait_http "http://127.0.0.1:3000/api/health"
  wait_http "http://127.0.0.1:9090/-/ready"

  log "Vérification de l'entrée Traefik, des en-têtes et des refus d'accès"
  public_oidc_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}')"
  public_frontend_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls -o jsonpath='{.data.FRONTEND_PUBLIC_URL}')"
  verify_frontend_static_assets "$public_oidc_url" "$public_frontend_url"
  edge_discovery="$(curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/realms/pme/.well-known/openid-configuration")"
  printf '%s' "$edge_discovery" | python3 -c 'import json,sys; d=json.load(sys.stdin); expected=sys.argv[1]+"/realms/pme"; assert d.get("issuer")==expected, f"Issuer OIDC inattendu : {d.get(chr(105)+chr(115)+chr(115)+chr(117)+chr(101)+chr(114))!r}, attendu {expected!r}"; print("Issuer OIDC public confirmé derrière Traefik.")' "$public_oidc_url"
  edge_headers="$(curl --silent --show-error --head "http://127.0.0.1:${EDGE_LOCAL_PORT}/")"
  silent_sso_headers="$(curl --silent --show-error --head "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html")"
  printf '%s' "$silent_sso_headers" | grep -iq '^X-Frame-Options: SAMEORIGIN' || die "Le callback OIDC silencieux doit autoriser uniquement l'intégration same-origin."
  printf '%s' "$silent_sso_headers" | grep -iq '^X-Content-Type-Options: nosniff' || die "L'en-tête nosniff est absent du callback OIDC silencieux."
  printf '%s' "$silent_sso_headers" | grep -Fiq "Content-Security-Policy: default-src 'none'; script-src 'unsafe-inline'; frame-ancestors 'self'; base-uri 'none'" || die "La CSP restrictive du callback OIDC silencieux est absente."
  curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html" | grep -Fq 'parent.postMessage(location.href, location.origin)' || die "Le callback OIDC silencieux servi par le frontend est incomplet."
  for header in "Strict-Transport-Security:" "X-Content-Type-Options: nosniff" "X-Frame-Options: DENY" "Referrer-Policy: strict-origin-when-cross-origin"; do
    printf '%s' "$edge_headers" | grep -iq "$header" || die "En-tête de sécurité absent de la réponse Traefik : $header"
  done
  api_denial="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/auth/me" || true)"
  [[ "$api_denial" == "401" ]] || die "La route API via Traefik devait refuser l'accès anonyme avec HTTP 401, reçu $api_denial."
  admin_denial="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/admin/products?limit=100" || true)"
  [[ "$admin_denial" == "401" ]] || die "La route administrative API devait refuser l'accès anonyme avec HTTP 401, reçu $admin_denial."
  admin_console_code="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/admin/realms/master" || true)"
  [[ "$admin_console_code" == "404" ]] || die "Le chemin Keycloak /admin doit rester non routé par Traefik (HTTP 404 attendu, reçu $admin_console_code)."
  log "Traefik : OIDC public, API protégée (401), console Keycloak non routée et en-têtes de sécurité confirmés."

  log "Vérification des cibles Prometheus, de PostgreSQL et des alertes"
  local targets_json query_json rules_json
  local prometheus_ready="false"
  for attempt in {1..30}; do
    targets_json="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/targets?state=active" 2>/dev/null || true)"
    if [[ -n "$targets_json" ]] && printf '%s' "$targets_json" | python3 -c '
import json, sys
data = json.load(sys.stdin)["data"]["activeTargets"]
expected = {"fastapi", "postgres", "keycloak", "kafka-order-audit-consumer"}
states = {target["labels"].get("job"): target["health"] for target in data}
missing = expected - set(states)
down = {name: states.get(name) for name in expected if states.get(name) != "up"}
if missing or down:
    raise SystemExit(f"Cibles manquantes={sorted(missing)}, indisponibles={down}")
' >/dev/null 2>&1; then
      query_json="$(curl --fail --silent --show-error --get --data-urlencode 'query=pg_up' "http://127.0.0.1:9090/api/v1/query" 2>/dev/null || true)"
      if [[ -n "$query_json" ]] && printf '%s' "$query_json" | python3 -c '
import json, sys
results = json.load(sys.stdin).get("data", {}).get("result", [])
values = [
    float(item["value"][1])
    for item in results
    if isinstance(item.get("value"), list) and len(item["value"]) == 2
]
if not any(value == 1.0 for value in values):
    raise SystemExit("La métrique pg_up ne confirme pas une connexion PostgreSQL valide.")
' >/dev/null 2>&1; then
        rules_json="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/rules?type=alert" 2>/dev/null || true)"
        if [[ -n "$rules_json" ]] && printf '%s' "$rules_json" | python3 -c '
import json, sys
groups = json.load(sys.stdin).get("data", {}).get("groups", [])
names = {rule.get("name") for group in groups for rule in group.get("rules", [])}
required = {"PmeScrapeTargetDown", "PmePostgresUnavailable", "PmeKafkaOrderConsumerDeadLettered"}
missing = required - names
if missing:
    raise SystemExit(f"Règles Prometheus absentes : {sorted(missing)}")
' >/dev/null 2>&1; then
          prometheus_ready="true"
          break
        fi
      fi
    fi
    sleep 2
  done
  [[ "$prometheus_ready" == "true" ]] || die "Prometheus n'a pas rendu UP les quatre cibles, confirmé pg_up=1 et chargé les alertes dans les 60 secondes."
  log "Prometheus : 4 cibles métier UP, PostgreSQL joignable et règles d'alerte chargées."

  local keycloak_code
  keycloak_code="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:8081/realms/pme/.well-known/openid-configuration" || true)"
  case "$keycloak_code" in
    200|301|302|303|307|308) log "Endpoint OIDC Keycloak joignable (HTTP $keycloak_code)" ;;
    *) die "Endpoint OIDC Keycloak non disponible (HTTP $keycloak_code)." ;;
  esac

  verify_catalogue_and_stock
  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    seed_observability_metrics
  log "Vérification finale de la topologie, du quorum etcd et du placement des workloads"
    validate_lab_topology --namespace "$NAMESPACE"
  fi
  kube -n "$NAMESPACE" get pods -o wide
  print_urls
}

case "$ACTION" in
  status)
    run_status
    ;;
  stop)
    run_stop
    ;;
  up)
    trap 'rc=$?; if [[ "$rc" -ne 0 ]]; then echo; echo "Le déploiement a échoué. Diagnostic Kubernetes :" >&2; show_diagnostics >&2; fi' EXIT
    run_up
    trap - EXIT
    ;;
esac
\n'"$node"

label_local_cluster_nodes() {
  local index zone node
  for ((index = 0; index < K3D_SERVERS; index++)); do
    node="k3d-${CLUSTER_NAME}-server-${index}"
    zone="lab-zone-$((index + 1))"
    kube label node "$node" \
      pme.io/role=control-plane \
      topology.kubernetes.io/zone="$zone" --overwrite
  done

  for ((index = 0; index < K3D_AGENTS; index++)); do
    node="k3d-${CLUSTER_NAME}-agent-${index}"
    zone="lab-zone-$((index % 3 + 1))"
    kube label node "$node" \
      pme.io/role=worker \
      topology.kubernetes.io/zone="$zone" --overwrite
  done
}

validate_lab_topology() {
  PATH="$TOOL_BIN:$PATH" python3 "$ROOT_DIR/scripts/check_k3d_lab_topology.py" \
    --context "$TARGET_CONTEXT" \
    --expected-servers "$K3D_SERVERS" \
    --expected-agents "$K3D_AGENTS" "$@"
}

verify_custom_worker_nodes() {
  local workers
  workers="$(kube get nodes -l pme.io/role=worker -o name)"
  [[ -n "$workers" ]] || die "Le contexte local personnalisé doit avoir au moins un nœud portant pme.io/role=worker avant d'utiliser l'overlay de démonstration."
}

cluster_exists() {
  "$K3D_BIN" cluster list 2>/dev/null | awk -v cluster="$CLUSTER_NAME" '$1 == cluster { found=1 } END { exit !found }'
}

ensure_cluster() {
  ensure_k3d
  command -v docker >/dev/null 2>&1 || die "Docker CLI introuvable dans ce Codespace."
  docker info >/dev/null 2>&1 || die "Le moteur Docker n'est pas disponible. Vérifie que le Codespace a bien son moteur Docker."

  if cluster_exists; then
    log "Réutilisation du cluster K3d unique $CLUSTER_NAME"
    "$K3D_BIN" cluster start "$CLUSTER_NAME"
  else
    log "Création du cluster K3d $CLUSTER_NAME : $K3D_SERVERS serveurs etcd + $K3D_AGENTS agents"
    "$K3D_BIN" cluster create "$CLUSTER_NAME" \
      --image "$K3S_IMAGE" \
      --servers "$K3D_SERVERS" \
      --agents "$K3D_AGENTS" \
      --subnet auto \
      --wait --timeout 600s \
      --kubeconfig-update-default --kubeconfig-switch-context=false
  fi

  "$K3D_BIN" kubeconfig merge "$CLUSTER_NAME" --kubeconfig-merge-default --kubeconfig-switch-context=false >/dev/null
  kube config get-contexts -o name | grep -Fxq "$TARGET_CONTEXT" || die "Le contexte $TARGET_CONTEXT n'a pas été créé dans kubeconfig."

  verify_local_cluster_shape
  label_local_cluster_nodes
  validate_lab_topology
}

check_selected_context() {
  if [[ "$CUSTOM_CONTEXT" == "true" ]]; then
    ensure_kubectl
    kube config get-contexts -o name | grep -Fxq "$TARGET_CONTEXT" || die "Le contexte local $TARGET_CONTEXT n'existe pas dans kubeconfig."
  fi
}

stop_one_forward() {
  local name="$1" pid_file pid command_line
  pid_file="$PID_DIR/$name.pid"
  [[ -f "$pid_file" ]] || return 0
  pid="$(cat "$pid_file" 2>/dev/null || true)"

  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    command_line="$(ps -p "$pid" -o args= 2>/dev/null || true)"
    if [[ "$command_line" == *"port-forward"* ]]; then
      kill "$pid" 2>/dev/null || true
      for _ in {1..5}; do
        kill -0 "$pid" 2>/dev/null || break
        sleep 1
      done
      kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
    fi
  fi
  rm -f "$pid_file"
}

stop_forwards() {
  for name in edge frontend keycloak api grafana prometheus; do
    stop_one_forward "$name"
  done
}

show_diagnostics() {
  echo
  echo "État des nœuds :"
  kube get nodes -o wide 2>/dev/null || true

  echo
  echo "URL OIDC publique configurée (aucun secret affiché) :"
  kube -n "$NAMESPACE" get configmap pme-public-urls \
    -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}' 2>/dev/null || true
  echo

  echo
  echo "État des Pods et des Jobs dans $NAMESPACE :"
  kube -n "$NAMESPACE" get pods -o wide 2>/dev/null || true
  kube -n "$NAMESPACE" get jobs 2>/dev/null || true

  echo
  echo "Derniers événements Kubernetes :"
  kube -n "$NAMESPACE" get events --sort-by=.lastTimestamp 2>/dev/null | tail -n 30 || true

  echo
  echo "Journaux ciblés (frontend, Keycloak, API, Prometheus, Traefik) :"
  kube -n "$NAMESPACE" logs deployment/frontend --all-containers=true --tail=80 2>/dev/null || true
  kube -n "$NAMESPACE" logs statefulset/keycloak --all-containers=true --tail=40 2>/dev/null || true
  kube -n "$NAMESPACE" logs deployment/api --all-containers=true --tail=40 2>/dev/null || true
  kube -n "$NAMESPACE" logs deployment/prometheus --all-containers=true --tail=40 2>/dev/null || true
  kube -n kube-system logs deployment/traefik --all-containers=true --tail=40 2>/dev/null || true

  echo
  echo "Journaux des port-forward locaux :"
  local forward_log
  for forward_log in edge keycloak api prometheus grafana; do
    if [[ -f "$LOG_DIR/$forward_log.log" ]]; then
      echo "--- $forward_log ---"
      tail -n 20 "$LOG_DIR/$forward_log.log" 2>/dev/null || true
    fi
  done

  if [[ "$TARGET_CONTEXT" == "$DEFAULT_CONTEXT" ]] && command -v docker >/dev/null 2>&1; then
    echo
    echo "Vérification containerd sur les nœuds K3d :"
    local node
    while IFS= read -r node; do
      if docker exec "$node" /bin/ctr \
        --address /run/k3s/containerd/containerd.sock version 2>&1; then
        echo "containerd OK : $node"
      else
        echo "containerd indisponible : $node"
      fi
    done < <(k3d_expected_nodes)
  fi
}

start_port_forward() {
  local name="$1" service="$2" local_port="$3" target_port="$4" namespace="${5:-$NAMESPACE}" pid_file log_file bind_address pid command_line
  pid_file="$PID_DIR/$name.pid"
  log_file="$LOG_DIR/$name.log"

  stop_one_forward "$name"

  if python3 - "$local_port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
  then
    die "Le port local $local_port est déjà utilisé. Arrête le service qui l'occupe, puis relance le script."
  fi

  bind_address="127.0.0.1"
  if [[ -n "${CODESPACE_NAME-}" ]]; then
    bind_address="0.0.0.0"
  fi

  log "Ouverture du port-forward $service : $local_port -> $target_port"
  nohup "$KUBECTL_BIN" --context "$TARGET_CONTEXT" -n "$namespace" port-forward --address "$bind_address" "svc/$service" "$local_port:$target_port" > "$log_file" 2>&1 < /dev/null &
  pid="$!"
  printf '%s\n' "$pid" > "$pid_file"

  for _ in {1..20}; do
    if ! kill -0 "$pid" 2>/dev/null; then
      cat "$log_file" >&2 || true
      die "Le port-forward $service s'est arrêté prématurément."
    fi
    if python3 - "$local_port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
    then
      return 0
    fi
    sleep 1
  done

  cat "$log_file" >&2 || true
  die "Le port $local_port n'est pas devenu disponible pour $service."
}

wait_for_traefik_addon() {
  local attempt found="false"
  log "Attente de l'installation de l'add-on Traefik par K3s (maximum 5 minutes)"
  for attempt in {1..100}; do
    if kube -n kube-system get deployment traefik >/dev/null 2>&1; then
      found="true"
      break
    fi
    sleep 3
  done

  [[ "$found" == "true" ]] || {
    kube -n kube-system get pods -o wide >&2 || true
    die "Le Deployment Traefik fourni par K3s n'est pas apparu dans kube-system après 5 minutes."
  }

  kube -n kube-system rollout status deployment/traefik --timeout=300s
  kube wait --for=condition=Established crd/middlewares.traefik.io --timeout=120s
  log "Traefik est prêt et ses CRD Middleware sont établies."
}

wait_http() {
  local url="$1"
  for _ in {1..40}; do
    if curl --connect-timeout 3 --max-time 8 --fail --silent "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  die "Le service ne répond pas sur $url."
}

k3d_expected_nodes() {
  local index
  for ((index = 0; index < K3D_SERVERS; index++)); do
    printf 'k3d-%s-server-%s\n' "$CLUSTER_NAME" "$index"
  done
  for ((index = 0; index < K3D_AGENTS; index++)); do
    printf 'k3d-%s-agent-%s\n' "$CLUSTER_NAME" "$index"
  done
}

wait_for_k3d_containerd() {
  local attempt node all_ready
  log "Vérification de containerd sur les $((K3D_SERVERS + K3D_AGENTS)) nœuds K3d"
  for attempt in {1..30}; do
    all_ready="true"
    while IFS= read -r node; do
      if ! docker exec "$node" /bin/ctr \
        --address /run/k3s/containerd/containerd.sock version >/dev/null 2>&1; then
        all_ready="false"
        break
      fi
    done < <(k3d_expected_nodes)

    if [[ "$all_ready" == "true" ]]; then
      log "Containerd répond sur tous les nœuds K3d."
      return 0
    fi
    sleep 2
  done

  echo "ERREUR : containerd ne répond pas sur tous les nœuds après 60 secondes." >&2
  while IFS= read -r node; do
    if docker inspect "$node" >/dev/null 2>&1; then
      docker exec "$node" sh -c 'ps | grep "[c]ontainerd" || true' >&2 || true
    else
      echo "Nœud Docker absent : $node" >&2
    fi
  done < <(k3d_expected_nodes)
  return 1
}

verify_k3d_images_on_all_nodes() {
  local node images image
  while IFS= read -r node; do
    images="$(docker exec "$node" /bin/ctr \
      --address /run/k3s/containerd/containerd.sock \
      --namespace k8s.io images ls 2>&1)" || {
      echo "ERREUR : impossible de lire les images sur $node : $images" >&2
      return 1
    }

    for image in "$API_IMAGE" "$FRONTEND_IMAGE"; do
      if ! grep -Fq "$image" <<< "$images"; then
        echo "ERREUR : image absente sur $node : $image" >&2
        return 1
      fi
    done
    echo "Images API et frontend présentes sur $node."
  done < <(k3d_expected_nodes)
}

import_k3d_images_with_retry() {
  local attempt
  for attempt in 1 2 3; do
    log "Import des images dans K3d (tentative $attempt/3)"
    if "$K3D_BIN" image import --cluster "$CLUSTER_NAME" "$API_IMAGE" "$FRONTEND_IMAGE"; then
      if verify_k3d_images_on_all_nodes; then
        log "Les deux images sont vérifiées sur tous les nœuds K3d."
        return 0
      fi
    else
      echo "L'import K3d a échoué à la tentative $attempt/3." >&2
    fi

    if [[ "$attempt" -lt 3 ]]; then
      log "Attente du runtime containerd avant une nouvelle tentative d'import"
      wait_for_k3d_containerd || true
      sleep "$((attempt * 3))"
    fi
  done

  echo "ERREUR : les images API/frontend n'ont pas pu être importées et vérifiées sur les $((K3D_SERVERS + K3D_AGENTS)) nœuds." >&2
  return 1
}

build_local_application_images() {
  command -v docker >/dev/null 2>&1 || die "Docker est requis pour construire les images locales du projet."
  # Le laboratoire doit tester les images du commit courant, jamais une image distante potentiellement obsolète.
  log "Construction des images API et frontend depuis la branche courante"
  docker build --tag "$API_IMAGE" --file backend/Dockerfile backend
  log "Compilation du frontend statique pour K3d (Vite n'est pas exposé en mode développement)"
  docker build --tag "$FRONTEND_IMAGE" --file frontend/Dockerfile.k8s frontend

  case "$TARGET_CONTEXT" in
    k3d-*)
      [[ -x "$K3D_BIN" ]] || die "Le binaire k3d local est introuvable pour importer les images."
      if [[ "${TARGET_CONTEXT#k3d-}" == "$CLUSTER_NAME" ]]; then
        wait_for_k3d_containerd || die "Containerd n'est pas prêt sur tous les nœuds K3d."
        import_k3d_images_with_retry || die "Échec de l'import vérifié des images K3d."
      else
        "$K3D_BIN" image import --cluster "${TARGET_CONTEXT#k3d-}" "$API_IMAGE" "$FRONTEND_IMAGE"
      fi
      ;;
    kind-*)
      command -v kind >/dev/null 2>&1 || die "kind est requis pour importer les images dans $TARGET_CONTEXT."
      kind load docker-image "$API_IMAGE" "$FRONTEND_IMAGE" --name "${TARGET_CONTEXT#kind-}"
      ;;
    minikube)
      command -v minikube >/dev/null 2>&1 || die "minikube est requis pour importer les images."
      minikube image load "$API_IMAGE"
      minikube image load "$FRONTEND_IMAGE"
      ;;
    *)
      die "Import d'images locales non pris en charge pour le contexte $TARGET_CONTEXT."
      ;;
  esac
  log "Images locales importées : API et frontend issus du code de cette branche."
}

verify_catalogue_and_stock() {
  local products stores paris_id product_id availability
  products="$(curl --fail --silent --show-error "http://127.0.0.1:8000/products")"
  stores="$(curl --fail --silent --show-error "http://127.0.0.1:8000/stores")"

  printf '%s' "$products" | python3 -c 'import json,sys; p=json.load(sys.stdin); expected={f"PME-DEMO-{i:03d}" for i in range(1,7)}; actual={x.get("sku") for x in p}; assert len(p)==6 and actual==expected, f"Catalogue inattendu : {p!r}"; print("Catalogue API : six ouvrages vérifiés.")'
  printf '%s' "$stores" | python3 -c 'import json,sys; s=json.load(sys.stdin); assert len(s)==2 and any(x.get("code")=="DEMO-PARIS" for x in s), f"Magasins inattendus : {s!r}"; print("Magasins : Paris et Lyon vérifiés.")'

  paris_id="$(printf '%s' "$stores" | python3 -c 'import json,sys; print(next(x["id"] for x in json.load(sys.stdin) if x["code"]=="DEMO-PARIS"))')"
  product_id="$(printf '%s' "$products" | python3 -c 'import json,sys; print(next(x["id"] for x in json.load(sys.stdin) if x["sku"]=="PME-DEMO-001"))')"
  availability="$(curl --fail --silent --show-error "http://127.0.0.1:8000/stores/$paris_id/products/$product_id/availability")"
  printf '%s' "$availability" | python3 -c 'import json,sys; a=json.load(sys.stdin); q=a.get("quantity"); assert isinstance(q,int) and q>=0 and a.get("available") is (q>0), f"Disponibilité incohérente : {a!r}"; print("Disponibilité vérifiée (stock Paris : %s, disponible=%s)." % (q, a.get("available")))'

  curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/products" | python3 -c 'import json,sys; p=json.load(sys.stdin); expected={f"PME-DEMO-{i:03d}" for i in range(1,7)}; actual={x.get("sku") for x in p}; assert len(p)==6 and actual==expected, f"Proxy frontend inattendu : {p!r}"; print("Proxy frontend : six produits vérifiés.")'
}

verify_frontend_static_assets() {
  local expected_keycloak_url="$1"
  local expected_frontend_url="$2"
  log "Vérification des fichiers React compilés servis à travers Traefik"
  python3 - "$EDGE_LOCAL_PORT" "$expected_keycloak_url" "$expected_frontend_url" <<'PY'
from html.parser import HTMLParser
from urllib.request import urlopen
import sys

port, expected_keycloak, expected_frontend = sys.argv[1:]
base = f"http://127.0.0.1:{port}"

class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.javascript = []
        self.stylesheets = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "script" and attrs.get("src"):
            self.javascript.append(attrs["src"])
        if tag == "link" and "stylesheet" in attrs.get("rel", "").split():
            if attrs.get("href"):
                self.stylesheets.append(attrs["href"])

with urlopen(base + "/", timeout=10) as response:
    html = response.read().decode("utf-8")
    assert response.status == 200
    assert 'id="root"' in html, "Le point de montage React est absent."
    assert "/src/main.jsx" not in html, "Le frontend servi est encore le serveur Vite de développement."
    assert "/@vite/client" not in html and "/@fs/" not in html, "Un chemin interne Vite est encore publié."

parser = Assets()
parser.feed(html)
javascript = [item for item in parser.javascript if item.startswith("/assets/") and item.endswith(".js")]
stylesheets = [item for item in parser.stylesheets if item.startswith("/assets/") and item.endswith(".css")]
assert javascript, f"Aucun bundle JavaScript compilé trouvé dans index.html : {parser.javascript!r}"

for asset in javascript + stylesheets:
    with urlopen(base + asset, timeout=10) as response:
        payload = response.read()
        content_type = response.headers.get("Content-Type", "").lower()
        assert response.status == 200 and payload, f"Asset vide ou inaccessible : {asset}"
        if asset.endswith(".js"):
            assert "javascript" in content_type, f"Mauvais Content-Type pour {asset}: {content_type}"
            assert b"/@fs/" not in payload, f"Bundle de développement Vite détecté dans {asset}"
        else:
            assert "text/css" in content_type, f"Mauvais Content-Type pour {asset}: {content_type}"

with urlopen(base + "/runtime-config.js", timeout=10) as response:
    runtime_config = response.read().decode("utf-8")
    assert response.status == 200
    assert expected_keycloak in runtime_config, "URL Keycloak runtime différente du ConfigMap."
    assert expected_frontend in runtime_config, "Origine frontend runtime différente du ConfigMap."
    assert '"/api"' in runtime_config, "Base URL de l'API runtime absente."

with urlopen(base + "/healthz", timeout=10) as response:
    assert response.status == 200 and response.read().strip() == b"ok"

print(f"Frontend statique vérifié : {len(javascript)} bundle(s) JS, {len(stylesheets)} feuille(s) CSS, runtime OIDC/API cohérent.")
PY
}

seed_observability_metrics() {
  log "Génération d'un trafic de lecture contrôlé pour les graphiques API"
  for request in {1..30}; do
    curl --fail --silent --show-error "http://127.0.0.1:8000/products" >/dev/null
    curl --fail --silent --show-error "http://127.0.0.1:8000/stores" >/dev/null
  done

  log "Publication de cinq événements de commande via la Transactional Outbox"
  local event_id
  for event in {1..5}; do
    event_id="$(kube -n "$NAMESPACE" exec deployment/api -- python -m app.ops.kafka_outbox_smoke seed | tail -n 1)"
    [[ "$event_id" =~ ^[0-9a-fA-F-]{36}$ ]] || die "L'outil Outbox n'a pas retourné un identifiant d'événement valide."
    kube -n "$NAMESPACE" exec deployment/api -- python -m app.ops.kafka_outbox_smoke verify "$event_id"
  done

  log "Vérification de la découverte de chaque Pod API et consommateur Kafka"
  local targets_response discovery_ready="false"
  for attempt in {1..30}; do
    targets_response="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/targets?state=active" 2>/dev/null || true)"
    if printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
expected = {
    "fastapi": "API",
    "kafka-order-audit-consumer": "consommateur Kafka",
}
for job, label in expected.items():
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    if len(addresses) < 2:
        raise SystemExit(
            f"Prometheus doit scrapper chaque Pod {label} : "
            f"{len(addresses)} cible(s) UP trouvée(s)."
        )
    print(f"Prometheus scrappe {len(addresses)} Pods {label} séparément.")
' >/dev/null 2>&1; then
      discovery_ready="true"
      break
    fi
    sleep 2
  done
  [[ "$discovery_ready" == "true" ]] || {
    printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
for job, label in (("fastapi", "API"), ("kafka-order-audit-consumer", "consommateur Kafka")):
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    print(f"{label} : {len(addresses)} cible(s) Prometheus UP.")
' 2>/dev/null || true
    die "Prometheus n'a pas découvert séparément les deux réplicas API et les deux consommateurs Kafka après 60 secondes."
  }
  printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
for job, label in (("fastapi", "API"), ("kafka-order-audit-consumer", "consommateur Kafka")):
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    print(f"Prometheus scrappe {len(addresses)} Pods {label} séparément.")
'

  log "Attente du scrape Prometheus des cinq événements Kafka"
  local observed="false"
  local metrics_response
  for attempt in {1..30}; do
    metrics_response="$(curl --fail --silent --show-error --get --data-urlencode 'query=sum(pme_order_events_processed_total{job="kafka-order-audit-consumer"})' "http://127.0.0.1:9090/api/v1/query" 2>/dev/null || true)"
    if printf '%s' "$metrics_response" | python3 -c '
import json, sys
rows = json.load(sys.stdin).get("data", {}).get("result", [])
value = sum((float(row["value"][1]) for row in rows), 0.0)
if value < 5:
    raise SystemExit(1)
' >/dev/null 2>&1; then
      observed="true"
      break
    fi
    sleep 2
  done
  [[ "$observed" == "true" ]] || die "Prometheus n'a pas observé les cinq événements traités par Kafka sur l'ensemble des Pods."

  if [[ -n "${CODESPACE_NAME-}" ]]; then
    command -v uv >/dev/null 2>&1 || die "uv est requis dans Codespaces pour exécuter le scénario de refus Keycloak et vérifier Grafana."
    local keycloak_password grafana_password keycloak_public_url
    keycloak_password="$(python3 - "$ROOT_DIR/.local/k8s-demo-secrets.env" KEYCLOAK_ADMIN_PASSWORD <<'PY'
import sys
from pathlib import Path
values = dict(line.split("=", 1) for line in Path(sys.argv[1]).read_text().splitlines() if "=" in line)
print(values.get(sys.argv[2], ""))
PY
)"
    grafana_password="$(python3 - "$ROOT_DIR/.local/k8s-demo-secrets.env" GRAFANA_ADMIN_PASSWORD <<'PY'
import sys
from pathlib import Path
values = dict(line.split("=", 1) for line in Path(sys.argv[1]).read_text().splitlines() if "=" in line)
print(values.get(sys.argv[2], ""))
PY
)"
    [[ -n "$keycloak_password" && -n "$grafana_password" ]] || die "Les secrets Keycloak/Grafana sont absents du fichier local."

    # L'émetteur OIDC doit être l'URL publique réellement publiée par le ConfigMap :
    # HTTPS via le domaine de transfert Codespaces, HTTP localhost en exécution locale.
    # Les opérations d'administration restent sur le port-forward interne.
    keycloak_public_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}')"
    public_frontend_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.FRONTEND_PUBLIC_URL}')"
    public_api_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.API_PUBLIC_URL}')"
    case "$keycloak_public_url" in
      http://*|https://*) ;;
      *) die "URL OIDC publique absente ou invalide dans le ConfigMap pme-public-urls." ;;
    esac

    log "URL OIDC publique détectée pour la sonde : $keycloak_public_url"
    log "Simulation d'une authentification refusée et d'un accès API anonyme"
    KEYCLOAK_ADMIN_PASSWORD="$keycloak_password" \
      PME_EDGE_PORT="$EDGE_LOCAL_PORT" \
      FRONTEND_PUBLIC_URL="$public_frontend_url" \
      API_PUBLIC_URL="$public_api_url" \
      KEYCLOAK_PUBLIC_URL="$keycloak_public_url" \
      KEYCLOAK_INTERNAL_URL="http://127.0.0.1:8081" \
      API_BASE_URL="http://127.0.0.1:8000" \
      PROMETHEUS_URL="http://127.0.0.1:9090" \
      PYTHONPATH="$ROOT_DIR/backend${PYTHONPATH:+:$PYTHONPATH}" \
      uv run --project backend --locked --extra dev python scripts/simulate_keycloak_failed_login.py

    log "Validation des dashboards et requêtes PromQL depuis Grafana"
    GRAFANA_ADMIN_PASSWORD="$grafana_password" \
      GRAFANA_URL="http://127.0.0.1:3000" \
      PROMETHEUS_URL="http://127.0.0.1:9090" \
      uv run --project backend --locked --extra dev python scripts/check_observability_stack.py
  else
    log "Trafic API et événements Kafka préchargés ; la simulation Keycloak/Grafana complète s'exécute dans le Codespace."
  fi
}

print_urls() {
  local frontend keycloak api grafana prometheus
  if [[ -n "${CODESPACE_NAME-}" && -n "${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN-}" ]]; then
    local domain="$GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"
    frontend="https://$CODESPACE_NAME-${EDGE_LOCAL_PORT}.$domain"
    keycloak="https://$CODESPACE_NAME-8081.$domain"
    api="https://$CODESPACE_NAME-8000.$domain"
    grafana="https://$CODESPACE_NAME-3000.$domain"
    prometheus="https://$CODESPACE_NAME-9090.$domain"
  else
    frontend="http://localhost:${EDGE_LOCAL_PORT}"
    keycloak="http://localhost:8081"
    api="http://localhost:8000"
    grafana="http://localhost:3000"
    prometheus="http://localhost:9090"
  fi

  printf '\n=== La Petite Maison de l’Épouvante — laboratoire Kubernetes ===\n'
  printf 'Boutique / entrée Traefik : %s\n' "$frontend"
  printf 'OIDC public (realm pme)   : %s/realms/pme\n' "$frontend"
  printf 'Console Keycloak (privée) : %s/admin/\n' "$keycloak"
  printf 'API publique              : %s/api\n' "$frontend"
  printf 'API directe (privée)      : %s/health\n' "$api"
  printf 'Grafana     : %s (compte admin)\n' "$grafana"
  printf 'Prometheus  : %s\n' "$prometheus"
  printf 'Secrets     : %s/.local/k8s-demo-secrets.env\n' "$ROOT_DIR"
  printf 'Compte client : client-demo (rôle customer)\n'
  printf 'Compte admin métier : admin-demo (rôles customer, admin)\n'
  printf '%s\n' "Comptes métier : grep -E '^(PME_CUSTOMER_PASSWORD|PME_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env"
  printf '%s\n' "Admin Keycloak/Grafana : grep -E '^(KEYCLOAK_ADMIN_PASSWORD|GRAFANA_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env"
  printf 'Logs        : %s\n' "$LOG_DIR"
  printf '\nLes ports Codespaces restent privés par défaut.\n'
  printf 'Pour arrêter les accès et mettre le cluster en pause : bash scripts/k8s-demo.sh stop\n'
}

run_status() {
  ensure_kubectl
  check_selected_context
  log "Contexte Kubernetes : $TARGET_CONTEXT"
  kube get nodes -o wide -L pme.io/role -L topology.kubernetes.io/zone
  kube -n "$NAMESPACE" get pods -o wide
  kube -n "$NAMESPACE" get jobs
}

run_stop() {
  log "Arrêt des port-forward locaux"
  stop_forwards

  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    if [[ -x "$K3D_BIN" ]] && cluster_exists; then
      "$K3D_BIN" cluster stop "$CLUSTER_NAME"
      log "Cluster k3d arrêté. Les données du cluster ne sont pas supprimées."
    else
      log "Aucun cluster k3d $CLUSTER_NAME à arrêter."
    fi
  else
    log "Cluster $TARGET_CONTEXT laissé intact (contexte externe au cluster k3d PME)."
  fi
}

run_up() {
  ensure_kubectl
  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    ensure_cluster
  else
    check_selected_context
    verify_custom_worker_nodes
    log "Réutilisation du cluster local existant : $TARGET_CONTEXT"
  fi

  kube get nodes --request-timeout=30s >/dev/null || die "Le cluster $TARGET_CONTEXT ne répond pas."
  wait_for_traefik_addon
  build_local_application_images
  PATH="$TOOL_BIN:$PATH" PME_EDGE_PORT="$EDGE_LOCAL_PORT" KUBE_CONTEXT="$TARGET_CONTEXT" bash "$ROOT_DIR/scripts/bootstrap-k8s-demo.sh"

  log "Suppression des anciens Jobs ponctuels (migrations et provisionnement idempotents)"
  kube -n "$NAMESPACE" delete job \
    pme-db-migrate \
    pme-keycloak-client-config \
    pme-keycloak-demo-users \
    pme-kafka-init \
    pme-postgres-exporter-init \
    --ignore-not-found

  log "Déploiement Kustomize dans le namespace $NAMESPACE"
  kube apply -k deploy/k8s/overlays/demo

  # Les images locales gardent des tags stables : forcer un nouveau PodTemplate
  # garantit que les Pods réutilisent bien les images fraîchement importées.
  # Tous les processus backend utilisent la même image API (API et workers).
  # Prometheus monte sa configuration avec subPath et doit aussi redémarrer.
  log "Redémarrage contrôlé de Keycloak, de l'API, du frontend, des workers et de Prometheus"
  for deployment in api frontend outbox-relay order-audit-consumer prometheus; do
    kube -n "$NAMESPACE" rollout restart "deployment/$deployment"
  done
  kube -n "$NAMESPACE" rollout restart statefulset/keycloak

  log "Attente de PostgreSQL, Keycloak et Kafka"
  kube -n "$NAMESPACE" rollout status statefulset/postgres --timeout=300s
  kube -n "$NAMESPACE" rollout status statefulset/keycloak --timeout=360s
  kube -n "$NAMESPACE" rollout status statefulset/kafka --timeout=360s

  log "Attente de l'initialisation du compte de métriques PostgreSQL"
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-postgres-exporter-init --timeout=600s

  log "Attente des migrations, de la configuration OIDC et des topics Kafka"
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-db-migrate --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-keycloak-client-config --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-keycloak-demo-users --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-kafka-init --timeout=600s

  log "Attente de l'API, des workers et de la supervision"
  for deployment in api frontend outbox-relay order-audit-consumer postgres-exporter prometheus grafana; do
    kube -n "$NAMESPACE" rollout status "deployment/$deployment" --timeout=360s
  done

  log "Création idempotente des données de démonstration"
  kube -n "$NAMESPACE" exec deployment/api -- python -m app.seed_demo

  local bind_notice
  bind_notice="127.0.0.1"
  if [[ -n "${CODESPACE_NAME-}" ]]; then
    bind_notice="0.0.0.0 (port-forward Codespaces)"
  fi
  log "Démarrage des port-forward sur $bind_notice"
  start_port_forward edge traefik "$EDGE_LOCAL_PORT" 80 kube-system
  start_port_forward keycloak keycloak 8081 8080
  start_port_forward api api 8000 8000
  start_port_forward grafana grafana 3000 3000
  start_port_forward prometheus prometheus 9090 9090

  log "Contrôles HTTP et vérification du catalogue"
  wait_http "http://127.0.0.1:8000/ready"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/runtime-config.js"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/healthz"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/realms/pme/.well-known/openid-configuration"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html"
  wait_http "http://127.0.0.1:3000/api/health"
  wait_http "http://127.0.0.1:9090/-/ready"

  log "Vérification de l'entrée Traefik, des en-têtes et des refus d'accès"
  public_oidc_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}')"
  public_frontend_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls -o jsonpath='{.data.FRONTEND_PUBLIC_URL}')"
  verify_frontend_static_assets "$public_oidc_url" "$public_frontend_url"
  edge_discovery="$(curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/realms/pme/.well-known/openid-configuration")"
  printf '%s' "$edge_discovery" | python3 -c 'import json,sys; d=json.load(sys.stdin); expected=sys.argv[1]+"/realms/pme"; assert d.get("issuer")==expected, f"Issuer OIDC inattendu : {d.get(chr(105)+chr(115)+chr(115)+chr(117)+chr(101)+chr(114))!r}, attendu {expected!r}"; print("Issuer OIDC public confirmé derrière Traefik.")' "$public_oidc_url"
  edge_headers="$(curl --silent --show-error --head "http://127.0.0.1:${EDGE_LOCAL_PORT}/")"
  silent_sso_headers="$(curl --silent --show-error --head "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html")"
  printf '%s' "$silent_sso_headers" | grep -iq '^X-Frame-Options: SAMEORIGIN' || die "Le callback OIDC silencieux doit autoriser uniquement l'intégration same-origin."
  printf '%s' "$silent_sso_headers" | grep -iq '^X-Content-Type-Options: nosniff' || die "L'en-tête nosniff est absent du callback OIDC silencieux."
  printf '%s' "$silent_sso_headers" | grep -Fiq "Content-Security-Policy: default-src 'none'; script-src 'unsafe-inline'; frame-ancestors 'self'; base-uri 'none'" || die "La CSP restrictive du callback OIDC silencieux est absente."
  curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html" | grep -Fq 'parent.postMessage(location.href, location.origin)' || die "Le callback OIDC silencieux servi par le frontend est incomplet."
  for header in "Strict-Transport-Security:" "X-Content-Type-Options: nosniff" "X-Frame-Options: DENY" "Referrer-Policy: strict-origin-when-cross-origin"; do
    printf '%s' "$edge_headers" | grep -iq "$header" || die "En-tête de sécurité absent de la réponse Traefik : $header"
  done
  api_denial="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/auth/me" || true)"
  [[ "$api_denial" == "401" ]] || die "La route API via Traefik devait refuser l'accès anonyme avec HTTP 401, reçu $api_denial."
  admin_denial="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/admin/products?limit=100" || true)"
  [[ "$admin_denial" == "401" ]] || die "La route administrative API devait refuser l'accès anonyme avec HTTP 401, reçu $admin_denial."
  admin_console_code="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/admin/realms/master" || true)"
  [[ "$admin_console_code" == "404" ]] || die "Le chemin Keycloak /admin doit rester non routé par Traefik (HTTP 404 attendu, reçu $admin_console_code)."
  log "Traefik : OIDC public, API protégée (401), console Keycloak non routée et en-têtes de sécurité confirmés."

  log "Vérification des cibles Prometheus, de PostgreSQL et des alertes"
  local targets_json query_json rules_json
  local prometheus_ready="false"
  for attempt in {1..30}; do
    targets_json="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/targets?state=active" 2>/dev/null || true)"
    if [[ -n "$targets_json" ]] && printf '%s' "$targets_json" | python3 -c '
import json, sys
data = json.load(sys.stdin)["data"]["activeTargets"]
expected = {"fastapi", "postgres", "keycloak", "kafka-order-audit-consumer"}
states = {target["labels"].get("job"): target["health"] for target in data}
missing = expected - set(states)
down = {name: states.get(name) for name in expected if states.get(name) != "up"}
if missing or down:
    raise SystemExit(f"Cibles manquantes={sorted(missing)}, indisponibles={down}")
' >/dev/null 2>&1; then
      query_json="$(curl --fail --silent --show-error --get --data-urlencode 'query=pg_up' "http://127.0.0.1:9090/api/v1/query" 2>/dev/null || true)"
      if [[ -n "$query_json" ]] && printf '%s' "$query_json" | python3 -c '
import json, sys
results = json.load(sys.stdin).get("data", {}).get("result", [])
values = [
    float(item["value"][1])
    for item in results
    if isinstance(item.get("value"), list) and len(item["value"]) == 2
]
if not any(value == 1.0 for value in values):
    raise SystemExit("La métrique pg_up ne confirme pas une connexion PostgreSQL valide.")
' >/dev/null 2>&1; then
        rules_json="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/rules?type=alert" 2>/dev/null || true)"
        if [[ -n "$rules_json" ]] && printf '%s' "$rules_json" | python3 -c '
import json, sys
groups = json.load(sys.stdin).get("data", {}).get("groups", [])
names = {rule.get("name") for group in groups for rule in group.get("rules", [])}
required = {"PmeScrapeTargetDown", "PmePostgresUnavailable", "PmeKafkaOrderConsumerDeadLettered"}
missing = required - names
if missing:
    raise SystemExit(f"Règles Prometheus absentes : {sorted(missing)}")
' >/dev/null 2>&1; then
          prometheus_ready="true"
          break
        fi
      fi
    fi
    sleep 2
  done
  [[ "$prometheus_ready" == "true" ]] || die "Prometheus n'a pas rendu UP les quatre cibles, confirmé pg_up=1 et chargé les alertes dans les 60 secondes."
  log "Prometheus : 4 cibles métier UP, PostgreSQL joignable et règles d'alerte chargées."

  local keycloak_code
  keycloak_code="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:8081/realms/pme/.well-known/openid-configuration" || true)"
  case "$keycloak_code" in
    200|301|302|303|307|308) log "Endpoint OIDC Keycloak joignable (HTTP $keycloak_code)" ;;
    *) die "Endpoint OIDC Keycloak non disponible (HTTP $keycloak_code)." ;;
  esac

  verify_catalogue_and_stock
  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    seed_observability_metrics
  log "Vérification finale de la topologie, du quorum etcd et du placement des workloads"
    validate_lab_topology --namespace "$NAMESPACE"
  fi
  kube -n "$NAMESPACE" get pods -o wide
  print_urls
}

case "$ACTION" in
  status)
    run_status
    ;;
  stop)
    run_stop
    ;;
  up)
    trap 'rc=$?; if [[ "$rc" -ne 0 ]]; then echo; echo "Le déploiement a échoué. Diagnostic Kubernetes :" >&2; show_diagnostics >&2; fi' EXIT
    run_up
    trap - EXIT
    ;;
esac
\n'* ]]; then
        missing="${missing}${node#node/} "
      fi
    done
    for ((index = 0; index < K3D_AGENTS; index++)); do
      node="node/k3d-${CLUSTER_NAME}-agent-${index}"
      if [[ 

label_local_cluster_nodes() {
  local index zone node
  for ((index = 0; index < K3D_SERVERS; index++)); do
    node="k3d-${CLUSTER_NAME}-server-${index}"
    zone="lab-zone-$((index + 1))"
    kube label node "$node" \
      pme.io/role=control-plane \
      topology.kubernetes.io/zone="$zone" --overwrite
  done

  for ((index = 0; index < K3D_AGENTS; index++)); do
    node="k3d-${CLUSTER_NAME}-agent-${index}"
    zone="lab-zone-$((index % 3 + 1))"
    kube label node "$node" \
      pme.io/role=worker \
      topology.kubernetes.io/zone="$zone" --overwrite
  done
}

validate_lab_topology() {
  PATH="$TOOL_BIN:$PATH" python3 "$ROOT_DIR/scripts/check_k3d_lab_topology.py" \
    --context "$TARGET_CONTEXT" \
    --expected-servers "$K3D_SERVERS" \
    --expected-agents "$K3D_AGENTS" "$@"
}

verify_custom_worker_nodes() {
  local workers
  workers="$(kube get nodes -l pme.io/role=worker -o name)"
  [[ -n "$workers" ]] || die "Le contexte local personnalisé doit avoir au moins un nœud portant pme.io/role=worker avant d'utiliser l'overlay de démonstration."
}

cluster_exists() {
  "$K3D_BIN" cluster list 2>/dev/null | awk -v cluster="$CLUSTER_NAME" '$1 == cluster { found=1 } END { exit !found }'
}

ensure_cluster() {
  ensure_k3d
  command -v docker >/dev/null 2>&1 || die "Docker CLI introuvable dans ce Codespace."
  docker info >/dev/null 2>&1 || die "Le moteur Docker n'est pas disponible. Vérifie que le Codespace a bien son moteur Docker."

  if cluster_exists; then
    log "Réutilisation du cluster K3d unique $CLUSTER_NAME"
    "$K3D_BIN" cluster start "$CLUSTER_NAME"
  else
    log "Création du cluster K3d $CLUSTER_NAME : $K3D_SERVERS serveurs etcd + $K3D_AGENTS agents"
    "$K3D_BIN" cluster create "$CLUSTER_NAME" \
      --image "$K3S_IMAGE" \
      --servers "$K3D_SERVERS" \
      --agents "$K3D_AGENTS" \
      --subnet auto \
      --wait --timeout 600s \
      --kubeconfig-update-default --kubeconfig-switch-context=false
  fi

  "$K3D_BIN" kubeconfig merge "$CLUSTER_NAME" --kubeconfig-merge-default --kubeconfig-switch-context=false >/dev/null
  kube config get-contexts -o name | grep -Fxq "$TARGET_CONTEXT" || die "Le contexte $TARGET_CONTEXT n'a pas été créé dans kubeconfig."

  verify_local_cluster_shape
  label_local_cluster_nodes
  validate_lab_topology
}

check_selected_context() {
  if [[ "$CUSTOM_CONTEXT" == "true" ]]; then
    ensure_kubectl
    kube config get-contexts -o name | grep -Fxq "$TARGET_CONTEXT" || die "Le contexte local $TARGET_CONTEXT n'existe pas dans kubeconfig."
  fi
}

stop_one_forward() {
  local name="$1" pid_file pid command_line
  pid_file="$PID_DIR/$name.pid"
  [[ -f "$pid_file" ]] || return 0
  pid="$(cat "$pid_file" 2>/dev/null || true)"

  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    command_line="$(ps -p "$pid" -o args= 2>/dev/null || true)"
    if [[ "$command_line" == *"port-forward"* ]]; then
      kill "$pid" 2>/dev/null || true
      for _ in {1..5}; do
        kill -0 "$pid" 2>/dev/null || break
        sleep 1
      done
      kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
    fi
  fi
  rm -f "$pid_file"
}

stop_forwards() {
  for name in edge frontend keycloak api grafana prometheus; do
    stop_one_forward "$name"
  done
}

show_diagnostics() {
  echo
  echo "État des nœuds :"
  kube get nodes -o wide 2>/dev/null || true

  echo
  echo "URL OIDC publique configurée (aucun secret affiché) :"
  kube -n "$NAMESPACE" get configmap pme-public-urls \
    -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}' 2>/dev/null || true
  echo

  echo
  echo "État des Pods et des Jobs dans $NAMESPACE :"
  kube -n "$NAMESPACE" get pods -o wide 2>/dev/null || true
  kube -n "$NAMESPACE" get jobs 2>/dev/null || true

  echo
  echo "Derniers événements Kubernetes :"
  kube -n "$NAMESPACE" get events --sort-by=.lastTimestamp 2>/dev/null | tail -n 30 || true

  echo
  echo "Journaux ciblés (frontend, Keycloak, API, Prometheus, Traefik) :"
  kube -n "$NAMESPACE" logs deployment/frontend --all-containers=true --tail=80 2>/dev/null || true
  kube -n "$NAMESPACE" logs statefulset/keycloak --all-containers=true --tail=40 2>/dev/null || true
  kube -n "$NAMESPACE" logs deployment/api --all-containers=true --tail=40 2>/dev/null || true
  kube -n "$NAMESPACE" logs deployment/prometheus --all-containers=true --tail=40 2>/dev/null || true
  kube -n kube-system logs deployment/traefik --all-containers=true --tail=40 2>/dev/null || true

  echo
  echo "Journaux des port-forward locaux :"
  local forward_log
  for forward_log in edge keycloak api prometheus grafana; do
    if [[ -f "$LOG_DIR/$forward_log.log" ]]; then
      echo "--- $forward_log ---"
      tail -n 20 "$LOG_DIR/$forward_log.log" 2>/dev/null || true
    fi
  done

  if [[ "$TARGET_CONTEXT" == "$DEFAULT_CONTEXT" ]] && command -v docker >/dev/null 2>&1; then
    echo
    echo "Vérification containerd sur les nœuds K3d :"
    local node
    while IFS= read -r node; do
      if docker exec "$node" /bin/ctr \
        --address /run/k3s/containerd/containerd.sock version 2>&1; then
        echo "containerd OK : $node"
      else
        echo "containerd indisponible : $node"
      fi
    done < <(k3d_expected_nodes)
  fi
}

start_port_forward() {
  local name="$1" service="$2" local_port="$3" target_port="$4" namespace="${5:-$NAMESPACE}" pid_file log_file bind_address pid command_line
  pid_file="$PID_DIR/$name.pid"
  log_file="$LOG_DIR/$name.log"

  stop_one_forward "$name"

  if python3 - "$local_port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
  then
    die "Le port local $local_port est déjà utilisé. Arrête le service qui l'occupe, puis relance le script."
  fi

  bind_address="127.0.0.1"
  if [[ -n "${CODESPACE_NAME-}" ]]; then
    bind_address="0.0.0.0"
  fi

  log "Ouverture du port-forward $service : $local_port -> $target_port"
  nohup "$KUBECTL_BIN" --context "$TARGET_CONTEXT" -n "$namespace" port-forward --address "$bind_address" "svc/$service" "$local_port:$target_port" > "$log_file" 2>&1 < /dev/null &
  pid="$!"
  printf '%s\n' "$pid" > "$pid_file"

  for _ in {1..20}; do
    if ! kill -0 "$pid" 2>/dev/null; then
      cat "$log_file" >&2 || true
      die "Le port-forward $service s'est arrêté prématurément."
    fi
    if python3 - "$local_port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
    then
      return 0
    fi
    sleep 1
  done

  cat "$log_file" >&2 || true
  die "Le port $local_port n'est pas devenu disponible pour $service."
}

wait_for_traefik_addon() {
  local attempt found="false"
  log "Attente de l'installation de l'add-on Traefik par K3s (maximum 5 minutes)"
  for attempt in {1..100}; do
    if kube -n kube-system get deployment traefik >/dev/null 2>&1; then
      found="true"
      break
    fi
    sleep 3
  done

  [[ "$found" == "true" ]] || {
    kube -n kube-system get pods -o wide >&2 || true
    die "Le Deployment Traefik fourni par K3s n'est pas apparu dans kube-system après 5 minutes."
  }

  kube -n kube-system rollout status deployment/traefik --timeout=300s
  kube wait --for=condition=Established crd/middlewares.traefik.io --timeout=120s
  log "Traefik est prêt et ses CRD Middleware sont établies."
}

wait_http() {
  local url="$1"
  for _ in {1..40}; do
    if curl --connect-timeout 3 --max-time 8 --fail --silent "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  die "Le service ne répond pas sur $url."
}

k3d_expected_nodes() {
  local index
  for ((index = 0; index < K3D_SERVERS; index++)); do
    printf 'k3d-%s-server-%s\n' "$CLUSTER_NAME" "$index"
  done
  for ((index = 0; index < K3D_AGENTS; index++)); do
    printf 'k3d-%s-agent-%s\n' "$CLUSTER_NAME" "$index"
  done
}

wait_for_k3d_containerd() {
  local attempt node all_ready
  log "Vérification de containerd sur les $((K3D_SERVERS + K3D_AGENTS)) nœuds K3d"
  for attempt in {1..30}; do
    all_ready="true"
    while IFS= read -r node; do
      if ! docker exec "$node" /bin/ctr \
        --address /run/k3s/containerd/containerd.sock version >/dev/null 2>&1; then
        all_ready="false"
        break
      fi
    done < <(k3d_expected_nodes)

    if [[ "$all_ready" == "true" ]]; then
      log "Containerd répond sur tous les nœuds K3d."
      return 0
    fi
    sleep 2
  done

  echo "ERREUR : containerd ne répond pas sur tous les nœuds après 60 secondes." >&2
  while IFS= read -r node; do
    if docker inspect "$node" >/dev/null 2>&1; then
      docker exec "$node" sh -c 'ps | grep "[c]ontainerd" || true' >&2 || true
    else
      echo "Nœud Docker absent : $node" >&2
    fi
  done < <(k3d_expected_nodes)
  return 1
}

verify_k3d_images_on_all_nodes() {
  local node images image
  while IFS= read -r node; do
    images="$(docker exec "$node" /bin/ctr \
      --address /run/k3s/containerd/containerd.sock \
      --namespace k8s.io images ls 2>&1)" || {
      echo "ERREUR : impossible de lire les images sur $node : $images" >&2
      return 1
    }

    for image in "$API_IMAGE" "$FRONTEND_IMAGE"; do
      if ! grep -Fq "$image" <<< "$images"; then
        echo "ERREUR : image absente sur $node : $image" >&2
        return 1
      fi
    done
    echo "Images API et frontend présentes sur $node."
  done < <(k3d_expected_nodes)
}

import_k3d_images_with_retry() {
  local attempt
  for attempt in 1 2 3; do
    log "Import des images dans K3d (tentative $attempt/3)"
    if "$K3D_BIN" image import --cluster "$CLUSTER_NAME" "$API_IMAGE" "$FRONTEND_IMAGE"; then
      if verify_k3d_images_on_all_nodes; then
        log "Les deux images sont vérifiées sur tous les nœuds K3d."
        return 0
      fi
    else
      echo "L'import K3d a échoué à la tentative $attempt/3." >&2
    fi

    if [[ "$attempt" -lt 3 ]]; then
      log "Attente du runtime containerd avant une nouvelle tentative d'import"
      wait_for_k3d_containerd || true
      sleep "$((attempt * 3))"
    fi
  done

  echo "ERREUR : les images API/frontend n'ont pas pu être importées et vérifiées sur les $((K3D_SERVERS + K3D_AGENTS)) nœuds." >&2
  return 1
}

build_local_application_images() {
  command -v docker >/dev/null 2>&1 || die "Docker est requis pour construire les images locales du projet."
  # Le laboratoire doit tester les images du commit courant, jamais une image distante potentiellement obsolète.
  log "Construction des images API et frontend depuis la branche courante"
  docker build --tag "$API_IMAGE" --file backend/Dockerfile backend
  log "Compilation du frontend statique pour K3d (Vite n'est pas exposé en mode développement)"
  docker build --tag "$FRONTEND_IMAGE" --file frontend/Dockerfile.k8s frontend

  case "$TARGET_CONTEXT" in
    k3d-*)
      [[ -x "$K3D_BIN" ]] || die "Le binaire k3d local est introuvable pour importer les images."
      if [[ "${TARGET_CONTEXT#k3d-}" == "$CLUSTER_NAME" ]]; then
        wait_for_k3d_containerd || die "Containerd n'est pas prêt sur tous les nœuds K3d."
        import_k3d_images_with_retry || die "Échec de l'import vérifié des images K3d."
      else
        "$K3D_BIN" image import --cluster "${TARGET_CONTEXT#k3d-}" "$API_IMAGE" "$FRONTEND_IMAGE"
      fi
      ;;
    kind-*)
      command -v kind >/dev/null 2>&1 || die "kind est requis pour importer les images dans $TARGET_CONTEXT."
      kind load docker-image "$API_IMAGE" "$FRONTEND_IMAGE" --name "${TARGET_CONTEXT#kind-}"
      ;;
    minikube)
      command -v minikube >/dev/null 2>&1 || die "minikube est requis pour importer les images."
      minikube image load "$API_IMAGE"
      minikube image load "$FRONTEND_IMAGE"
      ;;
    *)
      die "Import d'images locales non pris en charge pour le contexte $TARGET_CONTEXT."
      ;;
  esac
  log "Images locales importées : API et frontend issus du code de cette branche."
}

verify_catalogue_and_stock() {
  local products stores paris_id product_id availability
  products="$(curl --fail --silent --show-error "http://127.0.0.1:8000/products")"
  stores="$(curl --fail --silent --show-error "http://127.0.0.1:8000/stores")"

  printf '%s' "$products" | python3 -c 'import json,sys; p=json.load(sys.stdin); expected={f"PME-DEMO-{i:03d}" for i in range(1,7)}; actual={x.get("sku") for x in p}; assert len(p)==6 and actual==expected, f"Catalogue inattendu : {p!r}"; print("Catalogue API : six ouvrages vérifiés.")'
  printf '%s' "$stores" | python3 -c 'import json,sys; s=json.load(sys.stdin); assert len(s)==2 and any(x.get("code")=="DEMO-PARIS" for x in s), f"Magasins inattendus : {s!r}"; print("Magasins : Paris et Lyon vérifiés.")'

  paris_id="$(printf '%s' "$stores" | python3 -c 'import json,sys; print(next(x["id"] for x in json.load(sys.stdin) if x["code"]=="DEMO-PARIS"))')"
  product_id="$(printf '%s' "$products" | python3 -c 'import json,sys; print(next(x["id"] for x in json.load(sys.stdin) if x["sku"]=="PME-DEMO-001"))')"
  availability="$(curl --fail --silent --show-error "http://127.0.0.1:8000/stores/$paris_id/products/$product_id/availability")"
  printf '%s' "$availability" | python3 -c 'import json,sys; a=json.load(sys.stdin); q=a.get("quantity"); assert isinstance(q,int) and q>=0 and a.get("available") is (q>0), f"Disponibilité incohérente : {a!r}"; print("Disponibilité vérifiée (stock Paris : %s, disponible=%s)." % (q, a.get("available")))'

  curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/products" | python3 -c 'import json,sys; p=json.load(sys.stdin); expected={f"PME-DEMO-{i:03d}" for i in range(1,7)}; actual={x.get("sku") for x in p}; assert len(p)==6 and actual==expected, f"Proxy frontend inattendu : {p!r}"; print("Proxy frontend : six produits vérifiés.")'
}

verify_frontend_static_assets() {
  local expected_keycloak_url="$1"
  local expected_frontend_url="$2"
  log "Vérification des fichiers React compilés servis à travers Traefik"
  python3 - "$EDGE_LOCAL_PORT" "$expected_keycloak_url" "$expected_frontend_url" <<'PY'
from html.parser import HTMLParser
from urllib.request import urlopen
import sys

port, expected_keycloak, expected_frontend = sys.argv[1:]
base = f"http://127.0.0.1:{port}"

class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.javascript = []
        self.stylesheets = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "script" and attrs.get("src"):
            self.javascript.append(attrs["src"])
        if tag == "link" and "stylesheet" in attrs.get("rel", "").split():
            if attrs.get("href"):
                self.stylesheets.append(attrs["href"])

with urlopen(base + "/", timeout=10) as response:
    html = response.read().decode("utf-8")
    assert response.status == 200
    assert 'id="root"' in html, "Le point de montage React est absent."
    assert "/src/main.jsx" not in html, "Le frontend servi est encore le serveur Vite de développement."
    assert "/@vite/client" not in html and "/@fs/" not in html, "Un chemin interne Vite est encore publié."

parser = Assets()
parser.feed(html)
javascript = [item for item in parser.javascript if item.startswith("/assets/") and item.endswith(".js")]
stylesheets = [item for item in parser.stylesheets if item.startswith("/assets/") and item.endswith(".css")]
assert javascript, f"Aucun bundle JavaScript compilé trouvé dans index.html : {parser.javascript!r}"

for asset in javascript + stylesheets:
    with urlopen(base + asset, timeout=10) as response:
        payload = response.read()
        content_type = response.headers.get("Content-Type", "").lower()
        assert response.status == 200 and payload, f"Asset vide ou inaccessible : {asset}"
        if asset.endswith(".js"):
            assert "javascript" in content_type, f"Mauvais Content-Type pour {asset}: {content_type}"
            assert b"/@fs/" not in payload, f"Bundle de développement Vite détecté dans {asset}"
        else:
            assert "text/css" in content_type, f"Mauvais Content-Type pour {asset}: {content_type}"

with urlopen(base + "/runtime-config.js", timeout=10) as response:
    runtime_config = response.read().decode("utf-8")
    assert response.status == 200
    assert expected_keycloak in runtime_config, "URL Keycloak runtime différente du ConfigMap."
    assert expected_frontend in runtime_config, "Origine frontend runtime différente du ConfigMap."
    assert '"/api"' in runtime_config, "Base URL de l'API runtime absente."

with urlopen(base + "/healthz", timeout=10) as response:
    assert response.status == 200 and response.read().strip() == b"ok"

print(f"Frontend statique vérifié : {len(javascript)} bundle(s) JS, {len(stylesheets)} feuille(s) CSS, runtime OIDC/API cohérent.")
PY
}

seed_observability_metrics() {
  log "Génération d'un trafic de lecture contrôlé pour les graphiques API"
  for request in {1..30}; do
    curl --fail --silent --show-error "http://127.0.0.1:8000/products" >/dev/null
    curl --fail --silent --show-error "http://127.0.0.1:8000/stores" >/dev/null
  done

  log "Publication de cinq événements de commande via la Transactional Outbox"
  local event_id
  for event in {1..5}; do
    event_id="$(kube -n "$NAMESPACE" exec deployment/api -- python -m app.ops.kafka_outbox_smoke seed | tail -n 1)"
    [[ "$event_id" =~ ^[0-9a-fA-F-]{36}$ ]] || die "L'outil Outbox n'a pas retourné un identifiant d'événement valide."
    kube -n "$NAMESPACE" exec deployment/api -- python -m app.ops.kafka_outbox_smoke verify "$event_id"
  done

  log "Vérification de la découverte de chaque Pod API et consommateur Kafka"
  local targets_response discovery_ready="false"
  for attempt in {1..30}; do
    targets_response="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/targets?state=active" 2>/dev/null || true)"
    if printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
expected = {
    "fastapi": "API",
    "kafka-order-audit-consumer": "consommateur Kafka",
}
for job, label in expected.items():
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    if len(addresses) < 2:
        raise SystemExit(
            f"Prometheus doit scrapper chaque Pod {label} : "
            f"{len(addresses)} cible(s) UP trouvée(s)."
        )
    print(f"Prometheus scrappe {len(addresses)} Pods {label} séparément.")
' >/dev/null 2>&1; then
      discovery_ready="true"
      break
    fi
    sleep 2
  done
  [[ "$discovery_ready" == "true" ]] || {
    printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
for job, label in (("fastapi", "API"), ("kafka-order-audit-consumer", "consommateur Kafka")):
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    print(f"{label} : {len(addresses)} cible(s) Prometheus UP.")
' 2>/dev/null || true
    die "Prometheus n'a pas découvert séparément les deux réplicas API et les deux consommateurs Kafka après 60 secondes."
  }
  printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
for job, label in (("fastapi", "API"), ("kafka-order-audit-consumer", "consommateur Kafka")):
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    print(f"Prometheus scrappe {len(addresses)} Pods {label} séparément.")
'

  log "Attente du scrape Prometheus des cinq événements Kafka"
  local observed="false"
  local metrics_response
  for attempt in {1..30}; do
    metrics_response="$(curl --fail --silent --show-error --get --data-urlencode 'query=sum(pme_order_events_processed_total{job="kafka-order-audit-consumer"})' "http://127.0.0.1:9090/api/v1/query" 2>/dev/null || true)"
    if printf '%s' "$metrics_response" | python3 -c '
import json, sys
rows = json.load(sys.stdin).get("data", {}).get("result", [])
value = sum((float(row["value"][1]) for row in rows), 0.0)
if value < 5:
    raise SystemExit(1)
' >/dev/null 2>&1; then
      observed="true"
      break
    fi
    sleep 2
  done
  [[ "$observed" == "true" ]] || die "Prometheus n'a pas observé les cinq événements traités par Kafka sur l'ensemble des Pods."

  if [[ -n "${CODESPACE_NAME-}" ]]; then
    command -v uv >/dev/null 2>&1 || die "uv est requis dans Codespaces pour exécuter le scénario de refus Keycloak et vérifier Grafana."
    local keycloak_password grafana_password keycloak_public_url
    keycloak_password="$(python3 - "$ROOT_DIR/.local/k8s-demo-secrets.env" KEYCLOAK_ADMIN_PASSWORD <<'PY'
import sys
from pathlib import Path
values = dict(line.split("=", 1) for line in Path(sys.argv[1]).read_text().splitlines() if "=" in line)
print(values.get(sys.argv[2], ""))
PY
)"
    grafana_password="$(python3 - "$ROOT_DIR/.local/k8s-demo-secrets.env" GRAFANA_ADMIN_PASSWORD <<'PY'
import sys
from pathlib import Path
values = dict(line.split("=", 1) for line in Path(sys.argv[1]).read_text().splitlines() if "=" in line)
print(values.get(sys.argv[2], ""))
PY
)"
    [[ -n "$keycloak_password" && -n "$grafana_password" ]] || die "Les secrets Keycloak/Grafana sont absents du fichier local."

    # L'émetteur OIDC doit être l'URL publique réellement publiée par le ConfigMap :
    # HTTPS via le domaine de transfert Codespaces, HTTP localhost en exécution locale.
    # Les opérations d'administration restent sur le port-forward interne.
    keycloak_public_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}')"
    public_frontend_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.FRONTEND_PUBLIC_URL}')"
    public_api_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.API_PUBLIC_URL}')"
    case "$keycloak_public_url" in
      http://*|https://*) ;;
      *) die "URL OIDC publique absente ou invalide dans le ConfigMap pme-public-urls." ;;
    esac

    log "URL OIDC publique détectée pour la sonde : $keycloak_public_url"
    log "Simulation d'une authentification refusée et d'un accès API anonyme"
    KEYCLOAK_ADMIN_PASSWORD="$keycloak_password" \
      PME_EDGE_PORT="$EDGE_LOCAL_PORT" \
      FRONTEND_PUBLIC_URL="$public_frontend_url" \
      API_PUBLIC_URL="$public_api_url" \
      KEYCLOAK_PUBLIC_URL="$keycloak_public_url" \
      KEYCLOAK_INTERNAL_URL="http://127.0.0.1:8081" \
      API_BASE_URL="http://127.0.0.1:8000" \
      PROMETHEUS_URL="http://127.0.0.1:9090" \
      PYTHONPATH="$ROOT_DIR/backend${PYTHONPATH:+:$PYTHONPATH}" \
      uv run --project backend --locked --extra dev python scripts/simulate_keycloak_failed_login.py

    log "Validation des dashboards et requêtes PromQL depuis Grafana"
    GRAFANA_ADMIN_PASSWORD="$grafana_password" \
      GRAFANA_URL="http://127.0.0.1:3000" \
      PROMETHEUS_URL="http://127.0.0.1:9090" \
      uv run --project backend --locked --extra dev python scripts/check_observability_stack.py
  else
    log "Trafic API et événements Kafka préchargés ; la simulation Keycloak/Grafana complète s'exécute dans le Codespace."
  fi
}

print_urls() {
  local frontend keycloak api grafana prometheus
  if [[ -n "${CODESPACE_NAME-}" && -n "${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN-}" ]]; then
    local domain="$GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"
    frontend="https://$CODESPACE_NAME-${EDGE_LOCAL_PORT}.$domain"
    keycloak="https://$CODESPACE_NAME-8081.$domain"
    api="https://$CODESPACE_NAME-8000.$domain"
    grafana="https://$CODESPACE_NAME-3000.$domain"
    prometheus="https://$CODESPACE_NAME-9090.$domain"
  else
    frontend="http://localhost:${EDGE_LOCAL_PORT}"
    keycloak="http://localhost:8081"
    api="http://localhost:8000"
    grafana="http://localhost:3000"
    prometheus="http://localhost:9090"
  fi

  printf '\n=== La Petite Maison de l’Épouvante — laboratoire Kubernetes ===\n'
  printf 'Boutique / entrée Traefik : %s\n' "$frontend"
  printf 'OIDC public (realm pme)   : %s/realms/pme\n' "$frontend"
  printf 'Console Keycloak (privée) : %s/admin/\n' "$keycloak"
  printf 'API publique              : %s/api\n' "$frontend"
  printf 'API directe (privée)      : %s/health\n' "$api"
  printf 'Grafana     : %s (compte admin)\n' "$grafana"
  printf 'Prometheus  : %s\n' "$prometheus"
  printf 'Secrets     : %s/.local/k8s-demo-secrets.env\n' "$ROOT_DIR"
  printf 'Compte client : client-demo (rôle customer)\n'
  printf 'Compte admin métier : admin-demo (rôles customer, admin)\n'
  printf '%s\n' "Comptes métier : grep -E '^(PME_CUSTOMER_PASSWORD|PME_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env"
  printf '%s\n' "Admin Keycloak/Grafana : grep -E '^(KEYCLOAK_ADMIN_PASSWORD|GRAFANA_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env"
  printf 'Logs        : %s\n' "$LOG_DIR"
  printf '\nLes ports Codespaces restent privés par défaut.\n'
  printf 'Pour arrêter les accès et mettre le cluster en pause : bash scripts/k8s-demo.sh stop\n'
}

run_status() {
  ensure_kubectl
  check_selected_context
  log "Contexte Kubernetes : $TARGET_CONTEXT"
  kube get nodes -o wide -L pme.io/role -L topology.kubernetes.io/zone
  kube -n "$NAMESPACE" get pods -o wide
  kube -n "$NAMESPACE" get jobs
}

run_stop() {
  log "Arrêt des port-forward locaux"
  stop_forwards

  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    if [[ -x "$K3D_BIN" ]] && cluster_exists; then
      "$K3D_BIN" cluster stop "$CLUSTER_NAME"
      log "Cluster k3d arrêté. Les données du cluster ne sont pas supprimées."
    else
      log "Aucun cluster k3d $CLUSTER_NAME à arrêter."
    fi
  else
    log "Cluster $TARGET_CONTEXT laissé intact (contexte externe au cluster k3d PME)."
  fi
}

run_up() {
  ensure_kubectl
  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    ensure_cluster
  else
    check_selected_context
    verify_custom_worker_nodes
    log "Réutilisation du cluster local existant : $TARGET_CONTEXT"
  fi

  kube get nodes --request-timeout=30s >/dev/null || die "Le cluster $TARGET_CONTEXT ne répond pas."
  wait_for_traefik_addon
  build_local_application_images
  PATH="$TOOL_BIN:$PATH" PME_EDGE_PORT="$EDGE_LOCAL_PORT" KUBE_CONTEXT="$TARGET_CONTEXT" bash "$ROOT_DIR/scripts/bootstrap-k8s-demo.sh"

  log "Suppression des anciens Jobs ponctuels (migrations et provisionnement idempotents)"
  kube -n "$NAMESPACE" delete job \
    pme-db-migrate \
    pme-keycloak-client-config \
    pme-keycloak-demo-users \
    pme-kafka-init \
    pme-postgres-exporter-init \
    --ignore-not-found

  log "Déploiement Kustomize dans le namespace $NAMESPACE"
  kube apply -k deploy/k8s/overlays/demo

  # Les images locales gardent des tags stables : forcer un nouveau PodTemplate
  # garantit que les Pods réutilisent bien les images fraîchement importées.
  # Tous les processus backend utilisent la même image API (API et workers).
  # Prometheus monte sa configuration avec subPath et doit aussi redémarrer.
  log "Redémarrage contrôlé de Keycloak, de l'API, du frontend, des workers et de Prometheus"
  for deployment in api frontend outbox-relay order-audit-consumer prometheus; do
    kube -n "$NAMESPACE" rollout restart "deployment/$deployment"
  done
  kube -n "$NAMESPACE" rollout restart statefulset/keycloak

  log "Attente de PostgreSQL, Keycloak et Kafka"
  kube -n "$NAMESPACE" rollout status statefulset/postgres --timeout=300s
  kube -n "$NAMESPACE" rollout status statefulset/keycloak --timeout=360s
  kube -n "$NAMESPACE" rollout status statefulset/kafka --timeout=360s

  log "Attente de l'initialisation du compte de métriques PostgreSQL"
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-postgres-exporter-init --timeout=600s

  log "Attente des migrations, de la configuration OIDC et des topics Kafka"
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-db-migrate --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-keycloak-client-config --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-keycloak-demo-users --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-kafka-init --timeout=600s

  log "Attente de l'API, des workers et de la supervision"
  for deployment in api frontend outbox-relay order-audit-consumer postgres-exporter prometheus grafana; do
    kube -n "$NAMESPACE" rollout status "deployment/$deployment" --timeout=360s
  done

  log "Création idempotente des données de démonstration"
  kube -n "$NAMESPACE" exec deployment/api -- python -m app.seed_demo

  local bind_notice
  bind_notice="127.0.0.1"
  if [[ -n "${CODESPACE_NAME-}" ]]; then
    bind_notice="0.0.0.0 (port-forward Codespaces)"
  fi
  log "Démarrage des port-forward sur $bind_notice"
  start_port_forward edge traefik "$EDGE_LOCAL_PORT" 80 kube-system
  start_port_forward keycloak keycloak 8081 8080
  start_port_forward api api 8000 8000
  start_port_forward grafana grafana 3000 3000
  start_port_forward prometheus prometheus 9090 9090

  log "Contrôles HTTP et vérification du catalogue"
  wait_http "http://127.0.0.1:8000/ready"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/runtime-config.js"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/healthz"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/realms/pme/.well-known/openid-configuration"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html"
  wait_http "http://127.0.0.1:3000/api/health"
  wait_http "http://127.0.0.1:9090/-/ready"

  log "Vérification de l'entrée Traefik, des en-têtes et des refus d'accès"
  public_oidc_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}')"
  public_frontend_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls -o jsonpath='{.data.FRONTEND_PUBLIC_URL}')"
  verify_frontend_static_assets "$public_oidc_url" "$public_frontend_url"
  edge_discovery="$(curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/realms/pme/.well-known/openid-configuration")"
  printf '%s' "$edge_discovery" | python3 -c 'import json,sys; d=json.load(sys.stdin); expected=sys.argv[1]+"/realms/pme"; assert d.get("issuer")==expected, f"Issuer OIDC inattendu : {d.get(chr(105)+chr(115)+chr(115)+chr(117)+chr(101)+chr(114))!r}, attendu {expected!r}"; print("Issuer OIDC public confirmé derrière Traefik.")' "$public_oidc_url"
  edge_headers="$(curl --silent --show-error --head "http://127.0.0.1:${EDGE_LOCAL_PORT}/")"
  silent_sso_headers="$(curl --silent --show-error --head "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html")"
  printf '%s' "$silent_sso_headers" | grep -iq '^X-Frame-Options: SAMEORIGIN' || die "Le callback OIDC silencieux doit autoriser uniquement l'intégration same-origin."
  printf '%s' "$silent_sso_headers" | grep -iq '^X-Content-Type-Options: nosniff' || die "L'en-tête nosniff est absent du callback OIDC silencieux."
  printf '%s' "$silent_sso_headers" | grep -Fiq "Content-Security-Policy: default-src 'none'; script-src 'unsafe-inline'; frame-ancestors 'self'; base-uri 'none'" || die "La CSP restrictive du callback OIDC silencieux est absente."
  curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html" | grep -Fq 'parent.postMessage(location.href, location.origin)' || die "Le callback OIDC silencieux servi par le frontend est incomplet."
  for header in "Strict-Transport-Security:" "X-Content-Type-Options: nosniff" "X-Frame-Options: DENY" "Referrer-Policy: strict-origin-when-cross-origin"; do
    printf '%s' "$edge_headers" | grep -iq "$header" || die "En-tête de sécurité absent de la réponse Traefik : $header"
  done
  api_denial="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/auth/me" || true)"
  [[ "$api_denial" == "401" ]] || die "La route API via Traefik devait refuser l'accès anonyme avec HTTP 401, reçu $api_denial."
  admin_denial="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/admin/products?limit=100" || true)"
  [[ "$admin_denial" == "401" ]] || die "La route administrative API devait refuser l'accès anonyme avec HTTP 401, reçu $admin_denial."
  admin_console_code="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/admin/realms/master" || true)"
  [[ "$admin_console_code" == "404" ]] || die "Le chemin Keycloak /admin doit rester non routé par Traefik (HTTP 404 attendu, reçu $admin_console_code)."
  log "Traefik : OIDC public, API protégée (401), console Keycloak non routée et en-têtes de sécurité confirmés."

  log "Vérification des cibles Prometheus, de PostgreSQL et des alertes"
  local targets_json query_json rules_json
  local prometheus_ready="false"
  for attempt in {1..30}; do
    targets_json="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/targets?state=active" 2>/dev/null || true)"
    if [[ -n "$targets_json" ]] && printf '%s' "$targets_json" | python3 -c '
import json, sys
data = json.load(sys.stdin)["data"]["activeTargets"]
expected = {"fastapi", "postgres", "keycloak", "kafka-order-audit-consumer"}
states = {target["labels"].get("job"): target["health"] for target in data}
missing = expected - set(states)
down = {name: states.get(name) for name in expected if states.get(name) != "up"}
if missing or down:
    raise SystemExit(f"Cibles manquantes={sorted(missing)}, indisponibles={down}")
' >/dev/null 2>&1; then
      query_json="$(curl --fail --silent --show-error --get --data-urlencode 'query=pg_up' "http://127.0.0.1:9090/api/v1/query" 2>/dev/null || true)"
      if [[ -n "$query_json" ]] && printf '%s' "$query_json" | python3 -c '
import json, sys
results = json.load(sys.stdin).get("data", {}).get("result", [])
values = [
    float(item["value"][1])
    for item in results
    if isinstance(item.get("value"), list) and len(item["value"]) == 2
]
if not any(value == 1.0 for value in values):
    raise SystemExit("La métrique pg_up ne confirme pas une connexion PostgreSQL valide.")
' >/dev/null 2>&1; then
        rules_json="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/rules?type=alert" 2>/dev/null || true)"
        if [[ -n "$rules_json" ]] && printf '%s' "$rules_json" | python3 -c '
import json, sys
groups = json.load(sys.stdin).get("data", {}).get("groups", [])
names = {rule.get("name") for group in groups for rule in group.get("rules", [])}
required = {"PmeScrapeTargetDown", "PmePostgresUnavailable", "PmeKafkaOrderConsumerDeadLettered"}
missing = required - names
if missing:
    raise SystemExit(f"Règles Prometheus absentes : {sorted(missing)}")
' >/dev/null 2>&1; then
          prometheus_ready="true"
          break
        fi
      fi
    fi
    sleep 2
  done
  [[ "$prometheus_ready" == "true" ]] || die "Prometheus n'a pas rendu UP les quatre cibles, confirmé pg_up=1 et chargé les alertes dans les 60 secondes."
  log "Prometheus : 4 cibles métier UP, PostgreSQL joignable et règles d'alerte chargées."

  local keycloak_code
  keycloak_code="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:8081/realms/pme/.well-known/openid-configuration" || true)"
  case "$keycloak_code" in
    200|301|302|303|307|308) log "Endpoint OIDC Keycloak joignable (HTTP $keycloak_code)" ;;
    *) die "Endpoint OIDC Keycloak non disponible (HTTP $keycloak_code)." ;;
  esac

  verify_catalogue_and_stock
  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    seed_observability_metrics
  log "Vérification finale de la topologie, du quorum etcd et du placement des workloads"
    validate_lab_topology --namespace "$NAMESPACE"
  fi
  kube -n "$NAMESPACE" get pods -o wide
  print_urls
}

case "$ACTION" in
  status)
    run_status
    ;;
  stop)
    run_stop
    ;;
  up)
    trap 'rc=$?; if [[ "$rc" -ne 0 ]]; then echo; echo "Le déploiement a échoué. Diagnostic Kubernetes :" >&2; show_diagnostics >&2; fi' EXIT
    run_up
    trap - EXIT
    ;;
esac
\n'"$node_names"

label_local_cluster_nodes() {
  local index zone node
  for ((index = 0; index < K3D_SERVERS; index++)); do
    node="k3d-${CLUSTER_NAME}-server-${index}"
    zone="lab-zone-$((index + 1))"
    kube label node "$node" \
      pme.io/role=control-plane \
      topology.kubernetes.io/zone="$zone" --overwrite
  done

  for ((index = 0; index < K3D_AGENTS; index++)); do
    node="k3d-${CLUSTER_NAME}-agent-${index}"
    zone="lab-zone-$((index % 3 + 1))"
    kube label node "$node" \
      pme.io/role=worker \
      topology.kubernetes.io/zone="$zone" --overwrite
  done
}

validate_lab_topology() {
  PATH="$TOOL_BIN:$PATH" python3 "$ROOT_DIR/scripts/check_k3d_lab_topology.py" \
    --context "$TARGET_CONTEXT" \
    --expected-servers "$K3D_SERVERS" \
    --expected-agents "$K3D_AGENTS" "$@"
}

verify_custom_worker_nodes() {
  local workers
  workers="$(kube get nodes -l pme.io/role=worker -o name)"
  [[ -n "$workers" ]] || die "Le contexte local personnalisé doit avoir au moins un nœud portant pme.io/role=worker avant d'utiliser l'overlay de démonstration."
}

cluster_exists() {
  "$K3D_BIN" cluster list 2>/dev/null | awk -v cluster="$CLUSTER_NAME" '$1 == cluster { found=1 } END { exit !found }'
}

ensure_cluster() {
  ensure_k3d
  command -v docker >/dev/null 2>&1 || die "Docker CLI introuvable dans ce Codespace."
  docker info >/dev/null 2>&1 || die "Le moteur Docker n'est pas disponible. Vérifie que le Codespace a bien son moteur Docker."

  if cluster_exists; then
    log "Réutilisation du cluster K3d unique $CLUSTER_NAME"
    "$K3D_BIN" cluster start "$CLUSTER_NAME"
  else
    log "Création du cluster K3d $CLUSTER_NAME : $K3D_SERVERS serveurs etcd + $K3D_AGENTS agents"
    "$K3D_BIN" cluster create "$CLUSTER_NAME" \
      --image "$K3S_IMAGE" \
      --servers "$K3D_SERVERS" \
      --agents "$K3D_AGENTS" \
      --subnet auto \
      --wait --timeout 600s \
      --kubeconfig-update-default --kubeconfig-switch-context=false
  fi

  "$K3D_BIN" kubeconfig merge "$CLUSTER_NAME" --kubeconfig-merge-default --kubeconfig-switch-context=false >/dev/null
  kube config get-contexts -o name | grep -Fxq "$TARGET_CONTEXT" || die "Le contexte $TARGET_CONTEXT n'a pas été créé dans kubeconfig."

  verify_local_cluster_shape
  label_local_cluster_nodes
  validate_lab_topology
}

check_selected_context() {
  if [[ "$CUSTOM_CONTEXT" == "true" ]]; then
    ensure_kubectl
    kube config get-contexts -o name | grep -Fxq "$TARGET_CONTEXT" || die "Le contexte local $TARGET_CONTEXT n'existe pas dans kubeconfig."
  fi
}

stop_one_forward() {
  local name="$1" pid_file pid command_line
  pid_file="$PID_DIR/$name.pid"
  [[ -f "$pid_file" ]] || return 0
  pid="$(cat "$pid_file" 2>/dev/null || true)"

  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    command_line="$(ps -p "$pid" -o args= 2>/dev/null || true)"
    if [[ "$command_line" == *"port-forward"* ]]; then
      kill "$pid" 2>/dev/null || true
      for _ in {1..5}; do
        kill -0 "$pid" 2>/dev/null || break
        sleep 1
      done
      kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
    fi
  fi
  rm -f "$pid_file"
}

stop_forwards() {
  for name in edge frontend keycloak api grafana prometheus; do
    stop_one_forward "$name"
  done
}

show_diagnostics() {
  echo
  echo "État des nœuds :"
  kube get nodes -o wide 2>/dev/null || true

  echo
  echo "URL OIDC publique configurée (aucun secret affiché) :"
  kube -n "$NAMESPACE" get configmap pme-public-urls \
    -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}' 2>/dev/null || true
  echo

  echo
  echo "État des Pods et des Jobs dans $NAMESPACE :"
  kube -n "$NAMESPACE" get pods -o wide 2>/dev/null || true
  kube -n "$NAMESPACE" get jobs 2>/dev/null || true

  echo
  echo "Derniers événements Kubernetes :"
  kube -n "$NAMESPACE" get events --sort-by=.lastTimestamp 2>/dev/null | tail -n 30 || true

  echo
  echo "Journaux ciblés (frontend, Keycloak, API, Prometheus, Traefik) :"
  kube -n "$NAMESPACE" logs deployment/frontend --all-containers=true --tail=80 2>/dev/null || true
  kube -n "$NAMESPACE" logs statefulset/keycloak --all-containers=true --tail=40 2>/dev/null || true
  kube -n "$NAMESPACE" logs deployment/api --all-containers=true --tail=40 2>/dev/null || true
  kube -n "$NAMESPACE" logs deployment/prometheus --all-containers=true --tail=40 2>/dev/null || true
  kube -n kube-system logs deployment/traefik --all-containers=true --tail=40 2>/dev/null || true

  echo
  echo "Journaux des port-forward locaux :"
  local forward_log
  for forward_log in edge keycloak api prometheus grafana; do
    if [[ -f "$LOG_DIR/$forward_log.log" ]]; then
      echo "--- $forward_log ---"
      tail -n 20 "$LOG_DIR/$forward_log.log" 2>/dev/null || true
    fi
  done

  if [[ "$TARGET_CONTEXT" == "$DEFAULT_CONTEXT" ]] && command -v docker >/dev/null 2>&1; then
    echo
    echo "Vérification containerd sur les nœuds K3d :"
    local node
    while IFS= read -r node; do
      if docker exec "$node" /bin/ctr \
        --address /run/k3s/containerd/containerd.sock version 2>&1; then
        echo "containerd OK : $node"
      else
        echo "containerd indisponible : $node"
      fi
    done < <(k3d_expected_nodes)
  fi
}

start_port_forward() {
  local name="$1" service="$2" local_port="$3" target_port="$4" namespace="${5:-$NAMESPACE}" pid_file log_file bind_address pid command_line
  pid_file="$PID_DIR/$name.pid"
  log_file="$LOG_DIR/$name.log"

  stop_one_forward "$name"

  if python3 - "$local_port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
  then
    die "Le port local $local_port est déjà utilisé. Arrête le service qui l'occupe, puis relance le script."
  fi

  bind_address="127.0.0.1"
  if [[ -n "${CODESPACE_NAME-}" ]]; then
    bind_address="0.0.0.0"
  fi

  log "Ouverture du port-forward $service : $local_port -> $target_port"
  nohup "$KUBECTL_BIN" --context "$TARGET_CONTEXT" -n "$namespace" port-forward --address "$bind_address" "svc/$service" "$local_port:$target_port" > "$log_file" 2>&1 < /dev/null &
  pid="$!"
  printf '%s\n' "$pid" > "$pid_file"

  for _ in {1..20}; do
    if ! kill -0 "$pid" 2>/dev/null; then
      cat "$log_file" >&2 || true
      die "Le port-forward $service s'est arrêté prématurément."
    fi
    if python3 - "$local_port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
    then
      return 0
    fi
    sleep 1
  done

  cat "$log_file" >&2 || true
  die "Le port $local_port n'est pas devenu disponible pour $service."
}

wait_for_traefik_addon() {
  local attempt found="false"
  log "Attente de l'installation de l'add-on Traefik par K3s (maximum 5 minutes)"
  for attempt in {1..100}; do
    if kube -n kube-system get deployment traefik >/dev/null 2>&1; then
      found="true"
      break
    fi
    sleep 3
  done

  [[ "$found" == "true" ]] || {
    kube -n kube-system get pods -o wide >&2 || true
    die "Le Deployment Traefik fourni par K3s n'est pas apparu dans kube-system après 5 minutes."
  }

  kube -n kube-system rollout status deployment/traefik --timeout=300s
  kube wait --for=condition=Established crd/middlewares.traefik.io --timeout=120s
  log "Traefik est prêt et ses CRD Middleware sont établies."
}

wait_http() {
  local url="$1"
  for _ in {1..40}; do
    if curl --connect-timeout 3 --max-time 8 --fail --silent "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  die "Le service ne répond pas sur $url."
}

k3d_expected_nodes() {
  local index
  for ((index = 0; index < K3D_SERVERS; index++)); do
    printf 'k3d-%s-server-%s\n' "$CLUSTER_NAME" "$index"
  done
  for ((index = 0; index < K3D_AGENTS; index++)); do
    printf 'k3d-%s-agent-%s\n' "$CLUSTER_NAME" "$index"
  done
}

wait_for_k3d_containerd() {
  local attempt node all_ready
  log "Vérification de containerd sur les $((K3D_SERVERS + K3D_AGENTS)) nœuds K3d"
  for attempt in {1..30}; do
    all_ready="true"
    while IFS= read -r node; do
      if ! docker exec "$node" /bin/ctr \
        --address /run/k3s/containerd/containerd.sock version >/dev/null 2>&1; then
        all_ready="false"
        break
      fi
    done < <(k3d_expected_nodes)

    if [[ "$all_ready" == "true" ]]; then
      log "Containerd répond sur tous les nœuds K3d."
      return 0
    fi
    sleep 2
  done

  echo "ERREUR : containerd ne répond pas sur tous les nœuds après 60 secondes." >&2
  while IFS= read -r node; do
    if docker inspect "$node" >/dev/null 2>&1; then
      docker exec "$node" sh -c 'ps | grep "[c]ontainerd" || true' >&2 || true
    else
      echo "Nœud Docker absent : $node" >&2
    fi
  done < <(k3d_expected_nodes)
  return 1
}

verify_k3d_images_on_all_nodes() {
  local node images image
  while IFS= read -r node; do
    images="$(docker exec "$node" /bin/ctr \
      --address /run/k3s/containerd/containerd.sock \
      --namespace k8s.io images ls 2>&1)" || {
      echo "ERREUR : impossible de lire les images sur $node : $images" >&2
      return 1
    }

    for image in "$API_IMAGE" "$FRONTEND_IMAGE"; do
      if ! grep -Fq "$image" <<< "$images"; then
        echo "ERREUR : image absente sur $node : $image" >&2
        return 1
      fi
    done
    echo "Images API et frontend présentes sur $node."
  done < <(k3d_expected_nodes)
}

import_k3d_images_with_retry() {
  local attempt
  for attempt in 1 2 3; do
    log "Import des images dans K3d (tentative $attempt/3)"
    if "$K3D_BIN" image import --cluster "$CLUSTER_NAME" "$API_IMAGE" "$FRONTEND_IMAGE"; then
      if verify_k3d_images_on_all_nodes; then
        log "Les deux images sont vérifiées sur tous les nœuds K3d."
        return 0
      fi
    else
      echo "L'import K3d a échoué à la tentative $attempt/3." >&2
    fi

    if [[ "$attempt" -lt 3 ]]; then
      log "Attente du runtime containerd avant une nouvelle tentative d'import"
      wait_for_k3d_containerd || true
      sleep "$((attempt * 3))"
    fi
  done

  echo "ERREUR : les images API/frontend n'ont pas pu être importées et vérifiées sur les $((K3D_SERVERS + K3D_AGENTS)) nœuds." >&2
  return 1
}

build_local_application_images() {
  command -v docker >/dev/null 2>&1 || die "Docker est requis pour construire les images locales du projet."
  # Le laboratoire doit tester les images du commit courant, jamais une image distante potentiellement obsolète.
  log "Construction des images API et frontend depuis la branche courante"
  docker build --tag "$API_IMAGE" --file backend/Dockerfile backend
  log "Compilation du frontend statique pour K3d (Vite n'est pas exposé en mode développement)"
  docker build --tag "$FRONTEND_IMAGE" --file frontend/Dockerfile.k8s frontend

  case "$TARGET_CONTEXT" in
    k3d-*)
      [[ -x "$K3D_BIN" ]] || die "Le binaire k3d local est introuvable pour importer les images."
      if [[ "${TARGET_CONTEXT#k3d-}" == "$CLUSTER_NAME" ]]; then
        wait_for_k3d_containerd || die "Containerd n'est pas prêt sur tous les nœuds K3d."
        import_k3d_images_with_retry || die "Échec de l'import vérifié des images K3d."
      else
        "$K3D_BIN" image import --cluster "${TARGET_CONTEXT#k3d-}" "$API_IMAGE" "$FRONTEND_IMAGE"
      fi
      ;;
    kind-*)
      command -v kind >/dev/null 2>&1 || die "kind est requis pour importer les images dans $TARGET_CONTEXT."
      kind load docker-image "$API_IMAGE" "$FRONTEND_IMAGE" --name "${TARGET_CONTEXT#kind-}"
      ;;
    minikube)
      command -v minikube >/dev/null 2>&1 || die "minikube est requis pour importer les images."
      minikube image load "$API_IMAGE"
      minikube image load "$FRONTEND_IMAGE"
      ;;
    *)
      die "Import d'images locales non pris en charge pour le contexte $TARGET_CONTEXT."
      ;;
  esac
  log "Images locales importées : API et frontend issus du code de cette branche."
}

verify_catalogue_and_stock() {
  local products stores paris_id product_id availability
  products="$(curl --fail --silent --show-error "http://127.0.0.1:8000/products")"
  stores="$(curl --fail --silent --show-error "http://127.0.0.1:8000/stores")"

  printf '%s' "$products" | python3 -c 'import json,sys; p=json.load(sys.stdin); expected={f"PME-DEMO-{i:03d}" for i in range(1,7)}; actual={x.get("sku") for x in p}; assert len(p)==6 and actual==expected, f"Catalogue inattendu : {p!r}"; print("Catalogue API : six ouvrages vérifiés.")'
  printf '%s' "$stores" | python3 -c 'import json,sys; s=json.load(sys.stdin); assert len(s)==2 and any(x.get("code")=="DEMO-PARIS" for x in s), f"Magasins inattendus : {s!r}"; print("Magasins : Paris et Lyon vérifiés.")'

  paris_id="$(printf '%s' "$stores" | python3 -c 'import json,sys; print(next(x["id"] for x in json.load(sys.stdin) if x["code"]=="DEMO-PARIS"))')"
  product_id="$(printf '%s' "$products" | python3 -c 'import json,sys; print(next(x["id"] for x in json.load(sys.stdin) if x["sku"]=="PME-DEMO-001"))')"
  availability="$(curl --fail --silent --show-error "http://127.0.0.1:8000/stores/$paris_id/products/$product_id/availability")"
  printf '%s' "$availability" | python3 -c 'import json,sys; a=json.load(sys.stdin); q=a.get("quantity"); assert isinstance(q,int) and q>=0 and a.get("available") is (q>0), f"Disponibilité incohérente : {a!r}"; print("Disponibilité vérifiée (stock Paris : %s, disponible=%s)." % (q, a.get("available")))'

  curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/products" | python3 -c 'import json,sys; p=json.load(sys.stdin); expected={f"PME-DEMO-{i:03d}" for i in range(1,7)}; actual={x.get("sku") for x in p}; assert len(p)==6 and actual==expected, f"Proxy frontend inattendu : {p!r}"; print("Proxy frontend : six produits vérifiés.")'
}

verify_frontend_static_assets() {
  local expected_keycloak_url="$1"
  local expected_frontend_url="$2"
  log "Vérification des fichiers React compilés servis à travers Traefik"
  python3 - "$EDGE_LOCAL_PORT" "$expected_keycloak_url" "$expected_frontend_url" <<'PY'
from html.parser import HTMLParser
from urllib.request import urlopen
import sys

port, expected_keycloak, expected_frontend = sys.argv[1:]
base = f"http://127.0.0.1:{port}"

class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.javascript = []
        self.stylesheets = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "script" and attrs.get("src"):
            self.javascript.append(attrs["src"])
        if tag == "link" and "stylesheet" in attrs.get("rel", "").split():
            if attrs.get("href"):
                self.stylesheets.append(attrs["href"])

with urlopen(base + "/", timeout=10) as response:
    html = response.read().decode("utf-8")
    assert response.status == 200
    assert 'id="root"' in html, "Le point de montage React est absent."
    assert "/src/main.jsx" not in html, "Le frontend servi est encore le serveur Vite de développement."
    assert "/@vite/client" not in html and "/@fs/" not in html, "Un chemin interne Vite est encore publié."

parser = Assets()
parser.feed(html)
javascript = [item for item in parser.javascript if item.startswith("/assets/") and item.endswith(".js")]
stylesheets = [item for item in parser.stylesheets if item.startswith("/assets/") and item.endswith(".css")]
assert javascript, f"Aucun bundle JavaScript compilé trouvé dans index.html : {parser.javascript!r}"

for asset in javascript + stylesheets:
    with urlopen(base + asset, timeout=10) as response:
        payload = response.read()
        content_type = response.headers.get("Content-Type", "").lower()
        assert response.status == 200 and payload, f"Asset vide ou inaccessible : {asset}"
        if asset.endswith(".js"):
            assert "javascript" in content_type, f"Mauvais Content-Type pour {asset}: {content_type}"
            assert b"/@fs/" not in payload, f"Bundle de développement Vite détecté dans {asset}"
        else:
            assert "text/css" in content_type, f"Mauvais Content-Type pour {asset}: {content_type}"

with urlopen(base + "/runtime-config.js", timeout=10) as response:
    runtime_config = response.read().decode("utf-8")
    assert response.status == 200
    assert expected_keycloak in runtime_config, "URL Keycloak runtime différente du ConfigMap."
    assert expected_frontend in runtime_config, "Origine frontend runtime différente du ConfigMap."
    assert '"/api"' in runtime_config, "Base URL de l'API runtime absente."

with urlopen(base + "/healthz", timeout=10) as response:
    assert response.status == 200 and response.read().strip() == b"ok"

print(f"Frontend statique vérifié : {len(javascript)} bundle(s) JS, {len(stylesheets)} feuille(s) CSS, runtime OIDC/API cohérent.")
PY
}

seed_observability_metrics() {
  log "Génération d'un trafic de lecture contrôlé pour les graphiques API"
  for request in {1..30}; do
    curl --fail --silent --show-error "http://127.0.0.1:8000/products" >/dev/null
    curl --fail --silent --show-error "http://127.0.0.1:8000/stores" >/dev/null
  done

  log "Publication de cinq événements de commande via la Transactional Outbox"
  local event_id
  for event in {1..5}; do
    event_id="$(kube -n "$NAMESPACE" exec deployment/api -- python -m app.ops.kafka_outbox_smoke seed | tail -n 1)"
    [[ "$event_id" =~ ^[0-9a-fA-F-]{36}$ ]] || die "L'outil Outbox n'a pas retourné un identifiant d'événement valide."
    kube -n "$NAMESPACE" exec deployment/api -- python -m app.ops.kafka_outbox_smoke verify "$event_id"
  done

  log "Vérification de la découverte de chaque Pod API et consommateur Kafka"
  local targets_response discovery_ready="false"
  for attempt in {1..30}; do
    targets_response="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/targets?state=active" 2>/dev/null || true)"
    if printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
expected = {
    "fastapi": "API",
    "kafka-order-audit-consumer": "consommateur Kafka",
}
for job, label in expected.items():
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    if len(addresses) < 2:
        raise SystemExit(
            f"Prometheus doit scrapper chaque Pod {label} : "
            f"{len(addresses)} cible(s) UP trouvée(s)."
        )
    print(f"Prometheus scrappe {len(addresses)} Pods {label} séparément.")
' >/dev/null 2>&1; then
      discovery_ready="true"
      break
    fi
    sleep 2
  done
  [[ "$discovery_ready" == "true" ]] || {
    printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
for job, label in (("fastapi", "API"), ("kafka-order-audit-consumer", "consommateur Kafka")):
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    print(f"{label} : {len(addresses)} cible(s) Prometheus UP.")
' 2>/dev/null || true
    die "Prometheus n'a pas découvert séparément les deux réplicas API et les deux consommateurs Kafka après 60 secondes."
  }
  printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
for job, label in (("fastapi", "API"), ("kafka-order-audit-consumer", "consommateur Kafka")):
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    print(f"Prometheus scrappe {len(addresses)} Pods {label} séparément.")
'

  log "Attente du scrape Prometheus des cinq événements Kafka"
  local observed="false"
  local metrics_response
  for attempt in {1..30}; do
    metrics_response="$(curl --fail --silent --show-error --get --data-urlencode 'query=sum(pme_order_events_processed_total{job="kafka-order-audit-consumer"})' "http://127.0.0.1:9090/api/v1/query" 2>/dev/null || true)"
    if printf '%s' "$metrics_response" | python3 -c '
import json, sys
rows = json.load(sys.stdin).get("data", {}).get("result", [])
value = sum((float(row["value"][1]) for row in rows), 0.0)
if value < 5:
    raise SystemExit(1)
' >/dev/null 2>&1; then
      observed="true"
      break
    fi
    sleep 2
  done
  [[ "$observed" == "true" ]] || die "Prometheus n'a pas observé les cinq événements traités par Kafka sur l'ensemble des Pods."

  if [[ -n "${CODESPACE_NAME-}" ]]; then
    command -v uv >/dev/null 2>&1 || die "uv est requis dans Codespaces pour exécuter le scénario de refus Keycloak et vérifier Grafana."
    local keycloak_password grafana_password keycloak_public_url
    keycloak_password="$(python3 - "$ROOT_DIR/.local/k8s-demo-secrets.env" KEYCLOAK_ADMIN_PASSWORD <<'PY'
import sys
from pathlib import Path
values = dict(line.split("=", 1) for line in Path(sys.argv[1]).read_text().splitlines() if "=" in line)
print(values.get(sys.argv[2], ""))
PY
)"
    grafana_password="$(python3 - "$ROOT_DIR/.local/k8s-demo-secrets.env" GRAFANA_ADMIN_PASSWORD <<'PY'
import sys
from pathlib import Path
values = dict(line.split("=", 1) for line in Path(sys.argv[1]).read_text().splitlines() if "=" in line)
print(values.get(sys.argv[2], ""))
PY
)"
    [[ -n "$keycloak_password" && -n "$grafana_password" ]] || die "Les secrets Keycloak/Grafana sont absents du fichier local."

    # L'émetteur OIDC doit être l'URL publique réellement publiée par le ConfigMap :
    # HTTPS via le domaine de transfert Codespaces, HTTP localhost en exécution locale.
    # Les opérations d'administration restent sur le port-forward interne.
    keycloak_public_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}')"
    public_frontend_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.FRONTEND_PUBLIC_URL}')"
    public_api_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.API_PUBLIC_URL}')"
    case "$keycloak_public_url" in
      http://*|https://*) ;;
      *) die "URL OIDC publique absente ou invalide dans le ConfigMap pme-public-urls." ;;
    esac

    log "URL OIDC publique détectée pour la sonde : $keycloak_public_url"
    log "Simulation d'une authentification refusée et d'un accès API anonyme"
    KEYCLOAK_ADMIN_PASSWORD="$keycloak_password" \
      PME_EDGE_PORT="$EDGE_LOCAL_PORT" \
      FRONTEND_PUBLIC_URL="$public_frontend_url" \
      API_PUBLIC_URL="$public_api_url" \
      KEYCLOAK_PUBLIC_URL="$keycloak_public_url" \
      KEYCLOAK_INTERNAL_URL="http://127.0.0.1:8081" \
      API_BASE_URL="http://127.0.0.1:8000" \
      PROMETHEUS_URL="http://127.0.0.1:9090" \
      PYTHONPATH="$ROOT_DIR/backend${PYTHONPATH:+:$PYTHONPATH}" \
      uv run --project backend --locked --extra dev python scripts/simulate_keycloak_failed_login.py

    log "Validation des dashboards et requêtes PromQL depuis Grafana"
    GRAFANA_ADMIN_PASSWORD="$grafana_password" \
      GRAFANA_URL="http://127.0.0.1:3000" \
      PROMETHEUS_URL="http://127.0.0.1:9090" \
      uv run --project backend --locked --extra dev python scripts/check_observability_stack.py
  else
    log "Trafic API et événements Kafka préchargés ; la simulation Keycloak/Grafana complète s'exécute dans le Codespace."
  fi
}

print_urls() {
  local frontend keycloak api grafana prometheus
  if [[ -n "${CODESPACE_NAME-}" && -n "${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN-}" ]]; then
    local domain="$GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"
    frontend="https://$CODESPACE_NAME-${EDGE_LOCAL_PORT}.$domain"
    keycloak="https://$CODESPACE_NAME-8081.$domain"
    api="https://$CODESPACE_NAME-8000.$domain"
    grafana="https://$CODESPACE_NAME-3000.$domain"
    prometheus="https://$CODESPACE_NAME-9090.$domain"
  else
    frontend="http://localhost:${EDGE_LOCAL_PORT}"
    keycloak="http://localhost:8081"
    api="http://localhost:8000"
    grafana="http://localhost:3000"
    prometheus="http://localhost:9090"
  fi

  printf '\n=== La Petite Maison de l’Épouvante — laboratoire Kubernetes ===\n'
  printf 'Boutique / entrée Traefik : %s\n' "$frontend"
  printf 'OIDC public (realm pme)   : %s/realms/pme\n' "$frontend"
  printf 'Console Keycloak (privée) : %s/admin/\n' "$keycloak"
  printf 'API publique              : %s/api\n' "$frontend"
  printf 'API directe (privée)      : %s/health\n' "$api"
  printf 'Grafana     : %s (compte admin)\n' "$grafana"
  printf 'Prometheus  : %s\n' "$prometheus"
  printf 'Secrets     : %s/.local/k8s-demo-secrets.env\n' "$ROOT_DIR"
  printf 'Compte client : client-demo (rôle customer)\n'
  printf 'Compte admin métier : admin-demo (rôles customer, admin)\n'
  printf '%s\n' "Comptes métier : grep -E '^(PME_CUSTOMER_PASSWORD|PME_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env"
  printf '%s\n' "Admin Keycloak/Grafana : grep -E '^(KEYCLOAK_ADMIN_PASSWORD|GRAFANA_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env"
  printf 'Logs        : %s\n' "$LOG_DIR"
  printf '\nLes ports Codespaces restent privés par défaut.\n'
  printf 'Pour arrêter les accès et mettre le cluster en pause : bash scripts/k8s-demo.sh stop\n'
}

run_status() {
  ensure_kubectl
  check_selected_context
  log "Contexte Kubernetes : $TARGET_CONTEXT"
  kube get nodes -o wide -L pme.io/role -L topology.kubernetes.io/zone
  kube -n "$NAMESPACE" get pods -o wide
  kube -n "$NAMESPACE" get jobs
}

run_stop() {
  log "Arrêt des port-forward locaux"
  stop_forwards

  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    if [[ -x "$K3D_BIN" ]] && cluster_exists; then
      "$K3D_BIN" cluster stop "$CLUSTER_NAME"
      log "Cluster k3d arrêté. Les données du cluster ne sont pas supprimées."
    else
      log "Aucun cluster k3d $CLUSTER_NAME à arrêter."
    fi
  else
    log "Cluster $TARGET_CONTEXT laissé intact (contexte externe au cluster k3d PME)."
  fi
}

run_up() {
  ensure_kubectl
  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    ensure_cluster
  else
    check_selected_context
    verify_custom_worker_nodes
    log "Réutilisation du cluster local existant : $TARGET_CONTEXT"
  fi

  kube get nodes --request-timeout=30s >/dev/null || die "Le cluster $TARGET_CONTEXT ne répond pas."
  wait_for_traefik_addon
  build_local_application_images
  PATH="$TOOL_BIN:$PATH" PME_EDGE_PORT="$EDGE_LOCAL_PORT" KUBE_CONTEXT="$TARGET_CONTEXT" bash "$ROOT_DIR/scripts/bootstrap-k8s-demo.sh"

  log "Suppression des anciens Jobs ponctuels (migrations et provisionnement idempotents)"
  kube -n "$NAMESPACE" delete job \
    pme-db-migrate \
    pme-keycloak-client-config \
    pme-keycloak-demo-users \
    pme-kafka-init \
    pme-postgres-exporter-init \
    --ignore-not-found

  log "Déploiement Kustomize dans le namespace $NAMESPACE"
  kube apply -k deploy/k8s/overlays/demo

  # Les images locales gardent des tags stables : forcer un nouveau PodTemplate
  # garantit que les Pods réutilisent bien les images fraîchement importées.
  # Tous les processus backend utilisent la même image API (API et workers).
  # Prometheus monte sa configuration avec subPath et doit aussi redémarrer.
  log "Redémarrage contrôlé de Keycloak, de l'API, du frontend, des workers et de Prometheus"
  for deployment in api frontend outbox-relay order-audit-consumer prometheus; do
    kube -n "$NAMESPACE" rollout restart "deployment/$deployment"
  done
  kube -n "$NAMESPACE" rollout restart statefulset/keycloak

  log "Attente de PostgreSQL, Keycloak et Kafka"
  kube -n "$NAMESPACE" rollout status statefulset/postgres --timeout=300s
  kube -n "$NAMESPACE" rollout status statefulset/keycloak --timeout=360s
  kube -n "$NAMESPACE" rollout status statefulset/kafka --timeout=360s

  log "Attente de l'initialisation du compte de métriques PostgreSQL"
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-postgres-exporter-init --timeout=600s

  log "Attente des migrations, de la configuration OIDC et des topics Kafka"
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-db-migrate --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-keycloak-client-config --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-keycloak-demo-users --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-kafka-init --timeout=600s

  log "Attente de l'API, des workers et de la supervision"
  for deployment in api frontend outbox-relay order-audit-consumer postgres-exporter prometheus grafana; do
    kube -n "$NAMESPACE" rollout status "deployment/$deployment" --timeout=360s
  done

  log "Création idempotente des données de démonstration"
  kube -n "$NAMESPACE" exec deployment/api -- python -m app.seed_demo

  local bind_notice
  bind_notice="127.0.0.1"
  if [[ -n "${CODESPACE_NAME-}" ]]; then
    bind_notice="0.0.0.0 (port-forward Codespaces)"
  fi
  log "Démarrage des port-forward sur $bind_notice"
  start_port_forward edge traefik "$EDGE_LOCAL_PORT" 80 kube-system
  start_port_forward keycloak keycloak 8081 8080
  start_port_forward api api 8000 8000
  start_port_forward grafana grafana 3000 3000
  start_port_forward prometheus prometheus 9090 9090

  log "Contrôles HTTP et vérification du catalogue"
  wait_http "http://127.0.0.1:8000/ready"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/runtime-config.js"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/healthz"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/realms/pme/.well-known/openid-configuration"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html"
  wait_http "http://127.0.0.1:3000/api/health"
  wait_http "http://127.0.0.1:9090/-/ready"

  log "Vérification de l'entrée Traefik, des en-têtes et des refus d'accès"
  public_oidc_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}')"
  public_frontend_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls -o jsonpath='{.data.FRONTEND_PUBLIC_URL}')"
  verify_frontend_static_assets "$public_oidc_url" "$public_frontend_url"
  edge_discovery="$(curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/realms/pme/.well-known/openid-configuration")"
  printf '%s' "$edge_discovery" | python3 -c 'import json,sys; d=json.load(sys.stdin); expected=sys.argv[1]+"/realms/pme"; assert d.get("issuer")==expected, f"Issuer OIDC inattendu : {d.get(chr(105)+chr(115)+chr(115)+chr(117)+chr(101)+chr(114))!r}, attendu {expected!r}"; print("Issuer OIDC public confirmé derrière Traefik.")' "$public_oidc_url"
  edge_headers="$(curl --silent --show-error --head "http://127.0.0.1:${EDGE_LOCAL_PORT}/")"
  silent_sso_headers="$(curl --silent --show-error --head "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html")"
  printf '%s' "$silent_sso_headers" | grep -iq '^X-Frame-Options: SAMEORIGIN' || die "Le callback OIDC silencieux doit autoriser uniquement l'intégration same-origin."
  printf '%s' "$silent_sso_headers" | grep -iq '^X-Content-Type-Options: nosniff' || die "L'en-tête nosniff est absent du callback OIDC silencieux."
  printf '%s' "$silent_sso_headers" | grep -Fiq "Content-Security-Policy: default-src 'none'; script-src 'unsafe-inline'; frame-ancestors 'self'; base-uri 'none'" || die "La CSP restrictive du callback OIDC silencieux est absente."
  curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html" | grep -Fq 'parent.postMessage(location.href, location.origin)' || die "Le callback OIDC silencieux servi par le frontend est incomplet."
  for header in "Strict-Transport-Security:" "X-Content-Type-Options: nosniff" "X-Frame-Options: DENY" "Referrer-Policy: strict-origin-when-cross-origin"; do
    printf '%s' "$edge_headers" | grep -iq "$header" || die "En-tête de sécurité absent de la réponse Traefik : $header"
  done
  api_denial="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/auth/me" || true)"
  [[ "$api_denial" == "401" ]] || die "La route API via Traefik devait refuser l'accès anonyme avec HTTP 401, reçu $api_denial."
  admin_denial="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/admin/products?limit=100" || true)"
  [[ "$admin_denial" == "401" ]] || die "La route administrative API devait refuser l'accès anonyme avec HTTP 401, reçu $admin_denial."
  admin_console_code="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/admin/realms/master" || true)"
  [[ "$admin_console_code" == "404" ]] || die "Le chemin Keycloak /admin doit rester non routé par Traefik (HTTP 404 attendu, reçu $admin_console_code)."
  log "Traefik : OIDC public, API protégée (401), console Keycloak non routée et en-têtes de sécurité confirmés."

  log "Vérification des cibles Prometheus, de PostgreSQL et des alertes"
  local targets_json query_json rules_json
  local prometheus_ready="false"
  for attempt in {1..30}; do
    targets_json="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/targets?state=active" 2>/dev/null || true)"
    if [[ -n "$targets_json" ]] && printf '%s' "$targets_json" | python3 -c '
import json, sys
data = json.load(sys.stdin)["data"]["activeTargets"]
expected = {"fastapi", "postgres", "keycloak", "kafka-order-audit-consumer"}
states = {target["labels"].get("job"): target["health"] for target in data}
missing = expected - set(states)
down = {name: states.get(name) for name in expected if states.get(name) != "up"}
if missing or down:
    raise SystemExit(f"Cibles manquantes={sorted(missing)}, indisponibles={down}")
' >/dev/null 2>&1; then
      query_json="$(curl --fail --silent --show-error --get --data-urlencode 'query=pg_up' "http://127.0.0.1:9090/api/v1/query" 2>/dev/null || true)"
      if [[ -n "$query_json" ]] && printf '%s' "$query_json" | python3 -c '
import json, sys
results = json.load(sys.stdin).get("data", {}).get("result", [])
values = [
    float(item["value"][1])
    for item in results
    if isinstance(item.get("value"), list) and len(item["value"]) == 2
]
if not any(value == 1.0 for value in values):
    raise SystemExit("La métrique pg_up ne confirme pas une connexion PostgreSQL valide.")
' >/dev/null 2>&1; then
        rules_json="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/rules?type=alert" 2>/dev/null || true)"
        if [[ -n "$rules_json" ]] && printf '%s' "$rules_json" | python3 -c '
import json, sys
groups = json.load(sys.stdin).get("data", {}).get("groups", [])
names = {rule.get("name") for group in groups for rule in group.get("rules", [])}
required = {"PmeScrapeTargetDown", "PmePostgresUnavailable", "PmeKafkaOrderConsumerDeadLettered"}
missing = required - names
if missing:
    raise SystemExit(f"Règles Prometheus absentes : {sorted(missing)}")
' >/dev/null 2>&1; then
          prometheus_ready="true"
          break
        fi
      fi
    fi
    sleep 2
  done
  [[ "$prometheus_ready" == "true" ]] || die "Prometheus n'a pas rendu UP les quatre cibles, confirmé pg_up=1 et chargé les alertes dans les 60 secondes."
  log "Prometheus : 4 cibles métier UP, PostgreSQL joignable et règles d'alerte chargées."

  local keycloak_code
  keycloak_code="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:8081/realms/pme/.well-known/openid-configuration" || true)"
  case "$keycloak_code" in
    200|301|302|303|307|308) log "Endpoint OIDC Keycloak joignable (HTTP $keycloak_code)" ;;
    *) die "Endpoint OIDC Keycloak non disponible (HTTP $keycloak_code)." ;;
  esac

  verify_catalogue_and_stock
  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    seed_observability_metrics
  log "Vérification finale de la topologie, du quorum etcd et du placement des workloads"
    validate_lab_topology --namespace "$NAMESPACE"
  fi
  kube -n "$NAMESPACE" get pods -o wide
  print_urls
}

case "$ACTION" in
  status)
    run_status
    ;;
  stop)
    run_stop
    ;;
  up)
    trap 'rc=$?; if [[ "$rc" -ne 0 ]]; then echo; echo "Le déploiement a échoué. Diagnostic Kubernetes :" >&2; show_diagnostics >&2; fi' EXIT
    run_up
    trap - EXIT
    ;;
esac
\n' != *

label_local_cluster_nodes() {
  local index zone node
  for ((index = 0; index < K3D_SERVERS; index++)); do
    node="k3d-${CLUSTER_NAME}-server-${index}"
    zone="lab-zone-$((index + 1))"
    kube label node "$node" \
      pme.io/role=control-plane \
      topology.kubernetes.io/zone="$zone" --overwrite
  done

  for ((index = 0; index < K3D_AGENTS; index++)); do
    node="k3d-${CLUSTER_NAME}-agent-${index}"
    zone="lab-zone-$((index % 3 + 1))"
    kube label node "$node" \
      pme.io/role=worker \
      topology.kubernetes.io/zone="$zone" --overwrite
  done
}

validate_lab_topology() {
  PATH="$TOOL_BIN:$PATH" python3 "$ROOT_DIR/scripts/check_k3d_lab_topology.py" \
    --context "$TARGET_CONTEXT" \
    --expected-servers "$K3D_SERVERS" \
    --expected-agents "$K3D_AGENTS" "$@"
}

verify_custom_worker_nodes() {
  local workers
  workers="$(kube get nodes -l pme.io/role=worker -o name)"
  [[ -n "$workers" ]] || die "Le contexte local personnalisé doit avoir au moins un nœud portant pme.io/role=worker avant d'utiliser l'overlay de démonstration."
}

cluster_exists() {
  "$K3D_BIN" cluster list 2>/dev/null | awk -v cluster="$CLUSTER_NAME" '$1 == cluster { found=1 } END { exit !found }'
}

ensure_cluster() {
  ensure_k3d
  command -v docker >/dev/null 2>&1 || die "Docker CLI introuvable dans ce Codespace."
  docker info >/dev/null 2>&1 || die "Le moteur Docker n'est pas disponible. Vérifie que le Codespace a bien son moteur Docker."

  if cluster_exists; then
    log "Réutilisation du cluster K3d unique $CLUSTER_NAME"
    "$K3D_BIN" cluster start "$CLUSTER_NAME"
  else
    log "Création du cluster K3d $CLUSTER_NAME : $K3D_SERVERS serveurs etcd + $K3D_AGENTS agents"
    "$K3D_BIN" cluster create "$CLUSTER_NAME" \
      --image "$K3S_IMAGE" \
      --servers "$K3D_SERVERS" \
      --agents "$K3D_AGENTS" \
      --subnet auto \
      --wait --timeout 600s \
      --kubeconfig-update-default --kubeconfig-switch-context=false
  fi

  "$K3D_BIN" kubeconfig merge "$CLUSTER_NAME" --kubeconfig-merge-default --kubeconfig-switch-context=false >/dev/null
  kube config get-contexts -o name | grep -Fxq "$TARGET_CONTEXT" || die "Le contexte $TARGET_CONTEXT n'a pas été créé dans kubeconfig."

  verify_local_cluster_shape
  label_local_cluster_nodes
  validate_lab_topology
}

check_selected_context() {
  if [[ "$CUSTOM_CONTEXT" == "true" ]]; then
    ensure_kubectl
    kube config get-contexts -o name | grep -Fxq "$TARGET_CONTEXT" || die "Le contexte local $TARGET_CONTEXT n'existe pas dans kubeconfig."
  fi
}

stop_one_forward() {
  local name="$1" pid_file pid command_line
  pid_file="$PID_DIR/$name.pid"
  [[ -f "$pid_file" ]] || return 0
  pid="$(cat "$pid_file" 2>/dev/null || true)"

  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    command_line="$(ps -p "$pid" -o args= 2>/dev/null || true)"
    if [[ "$command_line" == *"port-forward"* ]]; then
      kill "$pid" 2>/dev/null || true
      for _ in {1..5}; do
        kill -0 "$pid" 2>/dev/null || break
        sleep 1
      done
      kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
    fi
  fi
  rm -f "$pid_file"
}

stop_forwards() {
  for name in edge frontend keycloak api grafana prometheus; do
    stop_one_forward "$name"
  done
}

show_diagnostics() {
  echo
  echo "État des nœuds :"
  kube get nodes -o wide 2>/dev/null || true

  echo
  echo "URL OIDC publique configurée (aucun secret affiché) :"
  kube -n "$NAMESPACE" get configmap pme-public-urls \
    -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}' 2>/dev/null || true
  echo

  echo
  echo "État des Pods et des Jobs dans $NAMESPACE :"
  kube -n "$NAMESPACE" get pods -o wide 2>/dev/null || true
  kube -n "$NAMESPACE" get jobs 2>/dev/null || true

  echo
  echo "Derniers événements Kubernetes :"
  kube -n "$NAMESPACE" get events --sort-by=.lastTimestamp 2>/dev/null | tail -n 30 || true

  echo
  echo "Journaux ciblés (frontend, Keycloak, API, Prometheus, Traefik) :"
  kube -n "$NAMESPACE" logs deployment/frontend --all-containers=true --tail=80 2>/dev/null || true
  kube -n "$NAMESPACE" logs statefulset/keycloak --all-containers=true --tail=40 2>/dev/null || true
  kube -n "$NAMESPACE" logs deployment/api --all-containers=true --tail=40 2>/dev/null || true
  kube -n "$NAMESPACE" logs deployment/prometheus --all-containers=true --tail=40 2>/dev/null || true
  kube -n kube-system logs deployment/traefik --all-containers=true --tail=40 2>/dev/null || true

  echo
  echo "Journaux des port-forward locaux :"
  local forward_log
  for forward_log in edge keycloak api prometheus grafana; do
    if [[ -f "$LOG_DIR/$forward_log.log" ]]; then
      echo "--- $forward_log ---"
      tail -n 20 "$LOG_DIR/$forward_log.log" 2>/dev/null || true
    fi
  done

  if [[ "$TARGET_CONTEXT" == "$DEFAULT_CONTEXT" ]] && command -v docker >/dev/null 2>&1; then
    echo
    echo "Vérification containerd sur les nœuds K3d :"
    local node
    while IFS= read -r node; do
      if docker exec "$node" /bin/ctr \
        --address /run/k3s/containerd/containerd.sock version 2>&1; then
        echo "containerd OK : $node"
      else
        echo "containerd indisponible : $node"
      fi
    done < <(k3d_expected_nodes)
  fi
}

start_port_forward() {
  local name="$1" service="$2" local_port="$3" target_port="$4" namespace="${5:-$NAMESPACE}" pid_file log_file bind_address pid command_line
  pid_file="$PID_DIR/$name.pid"
  log_file="$LOG_DIR/$name.log"

  stop_one_forward "$name"

  if python3 - "$local_port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
  then
    die "Le port local $local_port est déjà utilisé. Arrête le service qui l'occupe, puis relance le script."
  fi

  bind_address="127.0.0.1"
  if [[ -n "${CODESPACE_NAME-}" ]]; then
    bind_address="0.0.0.0"
  fi

  log "Ouverture du port-forward $service : $local_port -> $target_port"
  nohup "$KUBECTL_BIN" --context "$TARGET_CONTEXT" -n "$namespace" port-forward --address "$bind_address" "svc/$service" "$local_port:$target_port" > "$log_file" 2>&1 < /dev/null &
  pid="$!"
  printf '%s\n' "$pid" > "$pid_file"

  for _ in {1..20}; do
    if ! kill -0 "$pid" 2>/dev/null; then
      cat "$log_file" >&2 || true
      die "Le port-forward $service s'est arrêté prématurément."
    fi
    if python3 - "$local_port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
    then
      return 0
    fi
    sleep 1
  done

  cat "$log_file" >&2 || true
  die "Le port $local_port n'est pas devenu disponible pour $service."
}

wait_for_traefik_addon() {
  local attempt found="false"
  log "Attente de l'installation de l'add-on Traefik par K3s (maximum 5 minutes)"
  for attempt in {1..100}; do
    if kube -n kube-system get deployment traefik >/dev/null 2>&1; then
      found="true"
      break
    fi
    sleep 3
  done

  [[ "$found" == "true" ]] || {
    kube -n kube-system get pods -o wide >&2 || true
    die "Le Deployment Traefik fourni par K3s n'est pas apparu dans kube-system après 5 minutes."
  }

  kube -n kube-system rollout status deployment/traefik --timeout=300s
  kube wait --for=condition=Established crd/middlewares.traefik.io --timeout=120s
  log "Traefik est prêt et ses CRD Middleware sont établies."
}

wait_http() {
  local url="$1"
  for _ in {1..40}; do
    if curl --connect-timeout 3 --max-time 8 --fail --silent "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  die "Le service ne répond pas sur $url."
}

k3d_expected_nodes() {
  local index
  for ((index = 0; index < K3D_SERVERS; index++)); do
    printf 'k3d-%s-server-%s\n' "$CLUSTER_NAME" "$index"
  done
  for ((index = 0; index < K3D_AGENTS; index++)); do
    printf 'k3d-%s-agent-%s\n' "$CLUSTER_NAME" "$index"
  done
}

wait_for_k3d_containerd() {
  local attempt node all_ready
  log "Vérification de containerd sur les $((K3D_SERVERS + K3D_AGENTS)) nœuds K3d"
  for attempt in {1..30}; do
    all_ready="true"
    while IFS= read -r node; do
      if ! docker exec "$node" /bin/ctr \
        --address /run/k3s/containerd/containerd.sock version >/dev/null 2>&1; then
        all_ready="false"
        break
      fi
    done < <(k3d_expected_nodes)

    if [[ "$all_ready" == "true" ]]; then
      log "Containerd répond sur tous les nœuds K3d."
      return 0
    fi
    sleep 2
  done

  echo "ERREUR : containerd ne répond pas sur tous les nœuds après 60 secondes." >&2
  while IFS= read -r node; do
    if docker inspect "$node" >/dev/null 2>&1; then
      docker exec "$node" sh -c 'ps | grep "[c]ontainerd" || true' >&2 || true
    else
      echo "Nœud Docker absent : $node" >&2
    fi
  done < <(k3d_expected_nodes)
  return 1
}

verify_k3d_images_on_all_nodes() {
  local node images image
  while IFS= read -r node; do
    images="$(docker exec "$node" /bin/ctr \
      --address /run/k3s/containerd/containerd.sock \
      --namespace k8s.io images ls 2>&1)" || {
      echo "ERREUR : impossible de lire les images sur $node : $images" >&2
      return 1
    }

    for image in "$API_IMAGE" "$FRONTEND_IMAGE"; do
      if ! grep -Fq "$image" <<< "$images"; then
        echo "ERREUR : image absente sur $node : $image" >&2
        return 1
      fi
    done
    echo "Images API et frontend présentes sur $node."
  done < <(k3d_expected_nodes)
}

import_k3d_images_with_retry() {
  local attempt
  for attempt in 1 2 3; do
    log "Import des images dans K3d (tentative $attempt/3)"
    if "$K3D_BIN" image import --cluster "$CLUSTER_NAME" "$API_IMAGE" "$FRONTEND_IMAGE"; then
      if verify_k3d_images_on_all_nodes; then
        log "Les deux images sont vérifiées sur tous les nœuds K3d."
        return 0
      fi
    else
      echo "L'import K3d a échoué à la tentative $attempt/3." >&2
    fi

    if [[ "$attempt" -lt 3 ]]; then
      log "Attente du runtime containerd avant une nouvelle tentative d'import"
      wait_for_k3d_containerd || true
      sleep "$((attempt * 3))"
    fi
  done

  echo "ERREUR : les images API/frontend n'ont pas pu être importées et vérifiées sur les $((K3D_SERVERS + K3D_AGENTS)) nœuds." >&2
  return 1
}

build_local_application_images() {
  command -v docker >/dev/null 2>&1 || die "Docker est requis pour construire les images locales du projet."
  # Le laboratoire doit tester les images du commit courant, jamais une image distante potentiellement obsolète.
  log "Construction des images API et frontend depuis la branche courante"
  docker build --tag "$API_IMAGE" --file backend/Dockerfile backend
  log "Compilation du frontend statique pour K3d (Vite n'est pas exposé en mode développement)"
  docker build --tag "$FRONTEND_IMAGE" --file frontend/Dockerfile.k8s frontend

  case "$TARGET_CONTEXT" in
    k3d-*)
      [[ -x "$K3D_BIN" ]] || die "Le binaire k3d local est introuvable pour importer les images."
      if [[ "${TARGET_CONTEXT#k3d-}" == "$CLUSTER_NAME" ]]; then
        wait_for_k3d_containerd || die "Containerd n'est pas prêt sur tous les nœuds K3d."
        import_k3d_images_with_retry || die "Échec de l'import vérifié des images K3d."
      else
        "$K3D_BIN" image import --cluster "${TARGET_CONTEXT#k3d-}" "$API_IMAGE" "$FRONTEND_IMAGE"
      fi
      ;;
    kind-*)
      command -v kind >/dev/null 2>&1 || die "kind est requis pour importer les images dans $TARGET_CONTEXT."
      kind load docker-image "$API_IMAGE" "$FRONTEND_IMAGE" --name "${TARGET_CONTEXT#kind-}"
      ;;
    minikube)
      command -v minikube >/dev/null 2>&1 || die "minikube est requis pour importer les images."
      minikube image load "$API_IMAGE"
      minikube image load "$FRONTEND_IMAGE"
      ;;
    *)
      die "Import d'images locales non pris en charge pour le contexte $TARGET_CONTEXT."
      ;;
  esac
  log "Images locales importées : API et frontend issus du code de cette branche."
}

verify_catalogue_and_stock() {
  local products stores paris_id product_id availability
  products="$(curl --fail --silent --show-error "http://127.0.0.1:8000/products")"
  stores="$(curl --fail --silent --show-error "http://127.0.0.1:8000/stores")"

  printf '%s' "$products" | python3 -c 'import json,sys; p=json.load(sys.stdin); expected={f"PME-DEMO-{i:03d}" for i in range(1,7)}; actual={x.get("sku") for x in p}; assert len(p)==6 and actual==expected, f"Catalogue inattendu : {p!r}"; print("Catalogue API : six ouvrages vérifiés.")'
  printf '%s' "$stores" | python3 -c 'import json,sys; s=json.load(sys.stdin); assert len(s)==2 and any(x.get("code")=="DEMO-PARIS" for x in s), f"Magasins inattendus : {s!r}"; print("Magasins : Paris et Lyon vérifiés.")'

  paris_id="$(printf '%s' "$stores" | python3 -c 'import json,sys; print(next(x["id"] for x in json.load(sys.stdin) if x["code"]=="DEMO-PARIS"))')"
  product_id="$(printf '%s' "$products" | python3 -c 'import json,sys; print(next(x["id"] for x in json.load(sys.stdin) if x["sku"]=="PME-DEMO-001"))')"
  availability="$(curl --fail --silent --show-error "http://127.0.0.1:8000/stores/$paris_id/products/$product_id/availability")"
  printf '%s' "$availability" | python3 -c 'import json,sys; a=json.load(sys.stdin); q=a.get("quantity"); assert isinstance(q,int) and q>=0 and a.get("available") is (q>0), f"Disponibilité incohérente : {a!r}"; print("Disponibilité vérifiée (stock Paris : %s, disponible=%s)." % (q, a.get("available")))'

  curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/products" | python3 -c 'import json,sys; p=json.load(sys.stdin); expected={f"PME-DEMO-{i:03d}" for i in range(1,7)}; actual={x.get("sku") for x in p}; assert len(p)==6 and actual==expected, f"Proxy frontend inattendu : {p!r}"; print("Proxy frontend : six produits vérifiés.")'
}

verify_frontend_static_assets() {
  local expected_keycloak_url="$1"
  local expected_frontend_url="$2"
  log "Vérification des fichiers React compilés servis à travers Traefik"
  python3 - "$EDGE_LOCAL_PORT" "$expected_keycloak_url" "$expected_frontend_url" <<'PY'
from html.parser import HTMLParser
from urllib.request import urlopen
import sys

port, expected_keycloak, expected_frontend = sys.argv[1:]
base = f"http://127.0.0.1:{port}"

class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.javascript = []
        self.stylesheets = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "script" and attrs.get("src"):
            self.javascript.append(attrs["src"])
        if tag == "link" and "stylesheet" in attrs.get("rel", "").split():
            if attrs.get("href"):
                self.stylesheets.append(attrs["href"])

with urlopen(base + "/", timeout=10) as response:
    html = response.read().decode("utf-8")
    assert response.status == 200
    assert 'id="root"' in html, "Le point de montage React est absent."
    assert "/src/main.jsx" not in html, "Le frontend servi est encore le serveur Vite de développement."
    assert "/@vite/client" not in html and "/@fs/" not in html, "Un chemin interne Vite est encore publié."

parser = Assets()
parser.feed(html)
javascript = [item for item in parser.javascript if item.startswith("/assets/") and item.endswith(".js")]
stylesheets = [item for item in parser.stylesheets if item.startswith("/assets/") and item.endswith(".css")]
assert javascript, f"Aucun bundle JavaScript compilé trouvé dans index.html : {parser.javascript!r}"

for asset in javascript + stylesheets:
    with urlopen(base + asset, timeout=10) as response:
        payload = response.read()
        content_type = response.headers.get("Content-Type", "").lower()
        assert response.status == 200 and payload, f"Asset vide ou inaccessible : {asset}"
        if asset.endswith(".js"):
            assert "javascript" in content_type, f"Mauvais Content-Type pour {asset}: {content_type}"
            assert b"/@fs/" not in payload, f"Bundle de développement Vite détecté dans {asset}"
        else:
            assert "text/css" in content_type, f"Mauvais Content-Type pour {asset}: {content_type}"

with urlopen(base + "/runtime-config.js", timeout=10) as response:
    runtime_config = response.read().decode("utf-8")
    assert response.status == 200
    assert expected_keycloak in runtime_config, "URL Keycloak runtime différente du ConfigMap."
    assert expected_frontend in runtime_config, "Origine frontend runtime différente du ConfigMap."
    assert '"/api"' in runtime_config, "Base URL de l'API runtime absente."

with urlopen(base + "/healthz", timeout=10) as response:
    assert response.status == 200 and response.read().strip() == b"ok"

print(f"Frontend statique vérifié : {len(javascript)} bundle(s) JS, {len(stylesheets)} feuille(s) CSS, runtime OIDC/API cohérent.")
PY
}

seed_observability_metrics() {
  log "Génération d'un trafic de lecture contrôlé pour les graphiques API"
  for request in {1..30}; do
    curl --fail --silent --show-error "http://127.0.0.1:8000/products" >/dev/null
    curl --fail --silent --show-error "http://127.0.0.1:8000/stores" >/dev/null
  done

  log "Publication de cinq événements de commande via la Transactional Outbox"
  local event_id
  for event in {1..5}; do
    event_id="$(kube -n "$NAMESPACE" exec deployment/api -- python -m app.ops.kafka_outbox_smoke seed | tail -n 1)"
    [[ "$event_id" =~ ^[0-9a-fA-F-]{36}$ ]] || die "L'outil Outbox n'a pas retourné un identifiant d'événement valide."
    kube -n "$NAMESPACE" exec deployment/api -- python -m app.ops.kafka_outbox_smoke verify "$event_id"
  done

  log "Vérification de la découverte de chaque Pod API et consommateur Kafka"
  local targets_response discovery_ready="false"
  for attempt in {1..30}; do
    targets_response="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/targets?state=active" 2>/dev/null || true)"
    if printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
expected = {
    "fastapi": "API",
    "kafka-order-audit-consumer": "consommateur Kafka",
}
for job, label in expected.items():
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    if len(addresses) < 2:
        raise SystemExit(
            f"Prometheus doit scrapper chaque Pod {label} : "
            f"{len(addresses)} cible(s) UP trouvée(s)."
        )
    print(f"Prometheus scrappe {len(addresses)} Pods {label} séparément.")
' >/dev/null 2>&1; then
      discovery_ready="true"
      break
    fi
    sleep 2
  done
  [[ "$discovery_ready" == "true" ]] || {
    printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
for job, label in (("fastapi", "API"), ("kafka-order-audit-consumer", "consommateur Kafka")):
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    print(f"{label} : {len(addresses)} cible(s) Prometheus UP.")
' 2>/dev/null || true
    die "Prometheus n'a pas découvert séparément les deux réplicas API et les deux consommateurs Kafka après 60 secondes."
  }
  printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
for job, label in (("fastapi", "API"), ("kafka-order-audit-consumer", "consommateur Kafka")):
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    print(f"Prometheus scrappe {len(addresses)} Pods {label} séparément.")
'

  log "Attente du scrape Prometheus des cinq événements Kafka"
  local observed="false"
  local metrics_response
  for attempt in {1..30}; do
    metrics_response="$(curl --fail --silent --show-error --get --data-urlencode 'query=sum(pme_order_events_processed_total{job="kafka-order-audit-consumer"})' "http://127.0.0.1:9090/api/v1/query" 2>/dev/null || true)"
    if printf '%s' "$metrics_response" | python3 -c '
import json, sys
rows = json.load(sys.stdin).get("data", {}).get("result", [])
value = sum((float(row["value"][1]) for row in rows), 0.0)
if value < 5:
    raise SystemExit(1)
' >/dev/null 2>&1; then
      observed="true"
      break
    fi
    sleep 2
  done
  [[ "$observed" == "true" ]] || die "Prometheus n'a pas observé les cinq événements traités par Kafka sur l'ensemble des Pods."

  if [[ -n "${CODESPACE_NAME-}" ]]; then
    command -v uv >/dev/null 2>&1 || die "uv est requis dans Codespaces pour exécuter le scénario de refus Keycloak et vérifier Grafana."
    local keycloak_password grafana_password keycloak_public_url
    keycloak_password="$(python3 - "$ROOT_DIR/.local/k8s-demo-secrets.env" KEYCLOAK_ADMIN_PASSWORD <<'PY'
import sys
from pathlib import Path
values = dict(line.split("=", 1) for line in Path(sys.argv[1]).read_text().splitlines() if "=" in line)
print(values.get(sys.argv[2], ""))
PY
)"
    grafana_password="$(python3 - "$ROOT_DIR/.local/k8s-demo-secrets.env" GRAFANA_ADMIN_PASSWORD <<'PY'
import sys
from pathlib import Path
values = dict(line.split("=", 1) for line in Path(sys.argv[1]).read_text().splitlines() if "=" in line)
print(values.get(sys.argv[2], ""))
PY
)"
    [[ -n "$keycloak_password" && -n "$grafana_password" ]] || die "Les secrets Keycloak/Grafana sont absents du fichier local."

    # L'émetteur OIDC doit être l'URL publique réellement publiée par le ConfigMap :
    # HTTPS via le domaine de transfert Codespaces, HTTP localhost en exécution locale.
    # Les opérations d'administration restent sur le port-forward interne.
    keycloak_public_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}')"
    public_frontend_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.FRONTEND_PUBLIC_URL}')"
    public_api_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.API_PUBLIC_URL}')"
    case "$keycloak_public_url" in
      http://*|https://*) ;;
      *) die "URL OIDC publique absente ou invalide dans le ConfigMap pme-public-urls." ;;
    esac

    log "URL OIDC publique détectée pour la sonde : $keycloak_public_url"
    log "Simulation d'une authentification refusée et d'un accès API anonyme"
    KEYCLOAK_ADMIN_PASSWORD="$keycloak_password" \
      PME_EDGE_PORT="$EDGE_LOCAL_PORT" \
      FRONTEND_PUBLIC_URL="$public_frontend_url" \
      API_PUBLIC_URL="$public_api_url" \
      KEYCLOAK_PUBLIC_URL="$keycloak_public_url" \
      KEYCLOAK_INTERNAL_URL="http://127.0.0.1:8081" \
      API_BASE_URL="http://127.0.0.1:8000" \
      PROMETHEUS_URL="http://127.0.0.1:9090" \
      PYTHONPATH="$ROOT_DIR/backend${PYTHONPATH:+:$PYTHONPATH}" \
      uv run --project backend --locked --extra dev python scripts/simulate_keycloak_failed_login.py

    log "Validation des dashboards et requêtes PromQL depuis Grafana"
    GRAFANA_ADMIN_PASSWORD="$grafana_password" \
      GRAFANA_URL="http://127.0.0.1:3000" \
      PROMETHEUS_URL="http://127.0.0.1:9090" \
      uv run --project backend --locked --extra dev python scripts/check_observability_stack.py
  else
    log "Trafic API et événements Kafka préchargés ; la simulation Keycloak/Grafana complète s'exécute dans le Codespace."
  fi
}

print_urls() {
  local frontend keycloak api grafana prometheus
  if [[ -n "${CODESPACE_NAME-}" && -n "${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN-}" ]]; then
    local domain="$GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"
    frontend="https://$CODESPACE_NAME-${EDGE_LOCAL_PORT}.$domain"
    keycloak="https://$CODESPACE_NAME-8081.$domain"
    api="https://$CODESPACE_NAME-8000.$domain"
    grafana="https://$CODESPACE_NAME-3000.$domain"
    prometheus="https://$CODESPACE_NAME-9090.$domain"
  else
    frontend="http://localhost:${EDGE_LOCAL_PORT}"
    keycloak="http://localhost:8081"
    api="http://localhost:8000"
    grafana="http://localhost:3000"
    prometheus="http://localhost:9090"
  fi

  printf '\n=== La Petite Maison de l’Épouvante — laboratoire Kubernetes ===\n'
  printf 'Boutique / entrée Traefik : %s\n' "$frontend"
  printf 'OIDC public (realm pme)   : %s/realms/pme\n' "$frontend"
  printf 'Console Keycloak (privée) : %s/admin/\n' "$keycloak"
  printf 'API publique              : %s/api\n' "$frontend"
  printf 'API directe (privée)      : %s/health\n' "$api"
  printf 'Grafana     : %s (compte admin)\n' "$grafana"
  printf 'Prometheus  : %s\n' "$prometheus"
  printf 'Secrets     : %s/.local/k8s-demo-secrets.env\n' "$ROOT_DIR"
  printf 'Compte client : client-demo (rôle customer)\n'
  printf 'Compte admin métier : admin-demo (rôles customer, admin)\n'
  printf '%s\n' "Comptes métier : grep -E '^(PME_CUSTOMER_PASSWORD|PME_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env"
  printf '%s\n' "Admin Keycloak/Grafana : grep -E '^(KEYCLOAK_ADMIN_PASSWORD|GRAFANA_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env"
  printf 'Logs        : %s\n' "$LOG_DIR"
  printf '\nLes ports Codespaces restent privés par défaut.\n'
  printf 'Pour arrêter les accès et mettre le cluster en pause : bash scripts/k8s-demo.sh stop\n'
}

run_status() {
  ensure_kubectl
  check_selected_context
  log "Contexte Kubernetes : $TARGET_CONTEXT"
  kube get nodes -o wide -L pme.io/role -L topology.kubernetes.io/zone
  kube -n "$NAMESPACE" get pods -o wide
  kube -n "$NAMESPACE" get jobs
}

run_stop() {
  log "Arrêt des port-forward locaux"
  stop_forwards

  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    if [[ -x "$K3D_BIN" ]] && cluster_exists; then
      "$K3D_BIN" cluster stop "$CLUSTER_NAME"
      log "Cluster k3d arrêté. Les données du cluster ne sont pas supprimées."
    else
      log "Aucun cluster k3d $CLUSTER_NAME à arrêter."
    fi
  else
    log "Cluster $TARGET_CONTEXT laissé intact (contexte externe au cluster k3d PME)."
  fi
}

run_up() {
  ensure_kubectl
  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    ensure_cluster
  else
    check_selected_context
    verify_custom_worker_nodes
    log "Réutilisation du cluster local existant : $TARGET_CONTEXT"
  fi

  kube get nodes --request-timeout=30s >/dev/null || die "Le cluster $TARGET_CONTEXT ne répond pas."
  wait_for_traefik_addon
  build_local_application_images
  PATH="$TOOL_BIN:$PATH" PME_EDGE_PORT="$EDGE_LOCAL_PORT" KUBE_CONTEXT="$TARGET_CONTEXT" bash "$ROOT_DIR/scripts/bootstrap-k8s-demo.sh"

  log "Suppression des anciens Jobs ponctuels (migrations et provisionnement idempotents)"
  kube -n "$NAMESPACE" delete job \
    pme-db-migrate \
    pme-keycloak-client-config \
    pme-keycloak-demo-users \
    pme-kafka-init \
    pme-postgres-exporter-init \
    --ignore-not-found

  log "Déploiement Kustomize dans le namespace $NAMESPACE"
  kube apply -k deploy/k8s/overlays/demo

  # Les images locales gardent des tags stables : forcer un nouveau PodTemplate
  # garantit que les Pods réutilisent bien les images fraîchement importées.
  # Tous les processus backend utilisent la même image API (API et workers).
  # Prometheus monte sa configuration avec subPath et doit aussi redémarrer.
  log "Redémarrage contrôlé de Keycloak, de l'API, du frontend, des workers et de Prometheus"
  for deployment in api frontend outbox-relay order-audit-consumer prometheus; do
    kube -n "$NAMESPACE" rollout restart "deployment/$deployment"
  done
  kube -n "$NAMESPACE" rollout restart statefulset/keycloak

  log "Attente de PostgreSQL, Keycloak et Kafka"
  kube -n "$NAMESPACE" rollout status statefulset/postgres --timeout=300s
  kube -n "$NAMESPACE" rollout status statefulset/keycloak --timeout=360s
  kube -n "$NAMESPACE" rollout status statefulset/kafka --timeout=360s

  log "Attente de l'initialisation du compte de métriques PostgreSQL"
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-postgres-exporter-init --timeout=600s

  log "Attente des migrations, de la configuration OIDC et des topics Kafka"
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-db-migrate --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-keycloak-client-config --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-keycloak-demo-users --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-kafka-init --timeout=600s

  log "Attente de l'API, des workers et de la supervision"
  for deployment in api frontend outbox-relay order-audit-consumer postgres-exporter prometheus grafana; do
    kube -n "$NAMESPACE" rollout status "deployment/$deployment" --timeout=360s
  done

  log "Création idempotente des données de démonstration"
  kube -n "$NAMESPACE" exec deployment/api -- python -m app.seed_demo

  local bind_notice
  bind_notice="127.0.0.1"
  if [[ -n "${CODESPACE_NAME-}" ]]; then
    bind_notice="0.0.0.0 (port-forward Codespaces)"
  fi
  log "Démarrage des port-forward sur $bind_notice"
  start_port_forward edge traefik "$EDGE_LOCAL_PORT" 80 kube-system
  start_port_forward keycloak keycloak 8081 8080
  start_port_forward api api 8000 8000
  start_port_forward grafana grafana 3000 3000
  start_port_forward prometheus prometheus 9090 9090

  log "Contrôles HTTP et vérification du catalogue"
  wait_http "http://127.0.0.1:8000/ready"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/runtime-config.js"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/healthz"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/realms/pme/.well-known/openid-configuration"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html"
  wait_http "http://127.0.0.1:3000/api/health"
  wait_http "http://127.0.0.1:9090/-/ready"

  log "Vérification de l'entrée Traefik, des en-têtes et des refus d'accès"
  public_oidc_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}')"
  public_frontend_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls -o jsonpath='{.data.FRONTEND_PUBLIC_URL}')"
  verify_frontend_static_assets "$public_oidc_url" "$public_frontend_url"
  edge_discovery="$(curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/realms/pme/.well-known/openid-configuration")"
  printf '%s' "$edge_discovery" | python3 -c 'import json,sys; d=json.load(sys.stdin); expected=sys.argv[1]+"/realms/pme"; assert d.get("issuer")==expected, f"Issuer OIDC inattendu : {d.get(chr(105)+chr(115)+chr(115)+chr(117)+chr(101)+chr(114))!r}, attendu {expected!r}"; print("Issuer OIDC public confirmé derrière Traefik.")' "$public_oidc_url"
  edge_headers="$(curl --silent --show-error --head "http://127.0.0.1:${EDGE_LOCAL_PORT}/")"
  silent_sso_headers="$(curl --silent --show-error --head "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html")"
  printf '%s' "$silent_sso_headers" | grep -iq '^X-Frame-Options: SAMEORIGIN' || die "Le callback OIDC silencieux doit autoriser uniquement l'intégration same-origin."
  printf '%s' "$silent_sso_headers" | grep -iq '^X-Content-Type-Options: nosniff' || die "L'en-tête nosniff est absent du callback OIDC silencieux."
  printf '%s' "$silent_sso_headers" | grep -Fiq "Content-Security-Policy: default-src 'none'; script-src 'unsafe-inline'; frame-ancestors 'self'; base-uri 'none'" || die "La CSP restrictive du callback OIDC silencieux est absente."
  curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html" | grep -Fq 'parent.postMessage(location.href, location.origin)' || die "Le callback OIDC silencieux servi par le frontend est incomplet."
  for header in "Strict-Transport-Security:" "X-Content-Type-Options: nosniff" "X-Frame-Options: DENY" "Referrer-Policy: strict-origin-when-cross-origin"; do
    printf '%s' "$edge_headers" | grep -iq "$header" || die "En-tête de sécurité absent de la réponse Traefik : $header"
  done
  api_denial="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/auth/me" || true)"
  [[ "$api_denial" == "401" ]] || die "La route API via Traefik devait refuser l'accès anonyme avec HTTP 401, reçu $api_denial."
  admin_denial="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/admin/products?limit=100" || true)"
  [[ "$admin_denial" == "401" ]] || die "La route administrative API devait refuser l'accès anonyme avec HTTP 401, reçu $admin_denial."
  admin_console_code="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/admin/realms/master" || true)"
  [[ "$admin_console_code" == "404" ]] || die "Le chemin Keycloak /admin doit rester non routé par Traefik (HTTP 404 attendu, reçu $admin_console_code)."
  log "Traefik : OIDC public, API protégée (401), console Keycloak non routée et en-têtes de sécurité confirmés."

  log "Vérification des cibles Prometheus, de PostgreSQL et des alertes"
  local targets_json query_json rules_json
  local prometheus_ready="false"
  for attempt in {1..30}; do
    targets_json="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/targets?state=active" 2>/dev/null || true)"
    if [[ -n "$targets_json" ]] && printf '%s' "$targets_json" | python3 -c '
import json, sys
data = json.load(sys.stdin)["data"]["activeTargets"]
expected = {"fastapi", "postgres", "keycloak", "kafka-order-audit-consumer"}
states = {target["labels"].get("job"): target["health"] for target in data}
missing = expected - set(states)
down = {name: states.get(name) for name in expected if states.get(name) != "up"}
if missing or down:
    raise SystemExit(f"Cibles manquantes={sorted(missing)}, indisponibles={down}")
' >/dev/null 2>&1; then
      query_json="$(curl --fail --silent --show-error --get --data-urlencode 'query=pg_up' "http://127.0.0.1:9090/api/v1/query" 2>/dev/null || true)"
      if [[ -n "$query_json" ]] && printf '%s' "$query_json" | python3 -c '
import json, sys
results = json.load(sys.stdin).get("data", {}).get("result", [])
values = [
    float(item["value"][1])
    for item in results
    if isinstance(item.get("value"), list) and len(item["value"]) == 2
]
if not any(value == 1.0 for value in values):
    raise SystemExit("La métrique pg_up ne confirme pas une connexion PostgreSQL valide.")
' >/dev/null 2>&1; then
        rules_json="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/rules?type=alert" 2>/dev/null || true)"
        if [[ -n "$rules_json" ]] && printf '%s' "$rules_json" | python3 -c '
import json, sys
groups = json.load(sys.stdin).get("data", {}).get("groups", [])
names = {rule.get("name") for group in groups for rule in group.get("rules", [])}
required = {"PmeScrapeTargetDown", "PmePostgresUnavailable", "PmeKafkaOrderConsumerDeadLettered"}
missing = required - names
if missing:
    raise SystemExit(f"Règles Prometheus absentes : {sorted(missing)}")
' >/dev/null 2>&1; then
          prometheus_ready="true"
          break
        fi
      fi
    fi
    sleep 2
  done
  [[ "$prometheus_ready" == "true" ]] || die "Prometheus n'a pas rendu UP les quatre cibles, confirmé pg_up=1 et chargé les alertes dans les 60 secondes."
  log "Prometheus : 4 cibles métier UP, PostgreSQL joignable et règles d'alerte chargées."

  local keycloak_code
  keycloak_code="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:8081/realms/pme/.well-known/openid-configuration" || true)"
  case "$keycloak_code" in
    200|301|302|303|307|308) log "Endpoint OIDC Keycloak joignable (HTTP $keycloak_code)" ;;
    *) die "Endpoint OIDC Keycloak non disponible (HTTP $keycloak_code)." ;;
  esac

  verify_catalogue_and_stock
  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    seed_observability_metrics
  log "Vérification finale de la topologie, du quorum etcd et du placement des workloads"
    validate_lab_topology --namespace "$NAMESPACE"
  fi
  kube -n "$NAMESPACE" get pods -o wide
  print_urls
}

case "$ACTION" in
  status)
    run_status
    ;;
  stop)
    run_stop
    ;;
  up)
    trap 'rc=$?; if [[ "$rc" -ne 0 ]]; then echo; echo "Le déploiement a échoué. Diagnostic Kubernetes :" >&2; show_diagnostics >&2; fi' EXIT
    run_up
    trap - EXIT
    ;;
esac
\n'"$node"

label_local_cluster_nodes() {
  local index zone node
  for ((index = 0; index < K3D_SERVERS; index++)); do
    node="k3d-${CLUSTER_NAME}-server-${index}"
    zone="lab-zone-$((index + 1))"
    kube label node "$node" \
      pme.io/role=control-plane \
      topology.kubernetes.io/zone="$zone" --overwrite
  done

  for ((index = 0; index < K3D_AGENTS; index++)); do
    node="k3d-${CLUSTER_NAME}-agent-${index}"
    zone="lab-zone-$((index % 3 + 1))"
    kube label node "$node" \
      pme.io/role=worker \
      topology.kubernetes.io/zone="$zone" --overwrite
  done
}

validate_lab_topology() {
  PATH="$TOOL_BIN:$PATH" python3 "$ROOT_DIR/scripts/check_k3d_lab_topology.py" \
    --context "$TARGET_CONTEXT" \
    --expected-servers "$K3D_SERVERS" \
    --expected-agents "$K3D_AGENTS" "$@"
}

verify_custom_worker_nodes() {
  local workers
  workers="$(kube get nodes -l pme.io/role=worker -o name)"
  [[ -n "$workers" ]] || die "Le contexte local personnalisé doit avoir au moins un nœud portant pme.io/role=worker avant d'utiliser l'overlay de démonstration."
}

cluster_exists() {
  "$K3D_BIN" cluster list 2>/dev/null | awk -v cluster="$CLUSTER_NAME" '$1 == cluster { found=1 } END { exit !found }'
}

ensure_cluster() {
  ensure_k3d
  command -v docker >/dev/null 2>&1 || die "Docker CLI introuvable dans ce Codespace."
  docker info >/dev/null 2>&1 || die "Le moteur Docker n'est pas disponible. Vérifie que le Codespace a bien son moteur Docker."

  if cluster_exists; then
    log "Réutilisation du cluster K3d unique $CLUSTER_NAME"
    "$K3D_BIN" cluster start "$CLUSTER_NAME"
  else
    log "Création du cluster K3d $CLUSTER_NAME : $K3D_SERVERS serveurs etcd + $K3D_AGENTS agents"
    "$K3D_BIN" cluster create "$CLUSTER_NAME" \
      --image "$K3S_IMAGE" \
      --servers "$K3D_SERVERS" \
      --agents "$K3D_AGENTS" \
      --subnet auto \
      --wait --timeout 600s \
      --kubeconfig-update-default --kubeconfig-switch-context=false
  fi

  "$K3D_BIN" kubeconfig merge "$CLUSTER_NAME" --kubeconfig-merge-default --kubeconfig-switch-context=false >/dev/null
  kube config get-contexts -o name | grep -Fxq "$TARGET_CONTEXT" || die "Le contexte $TARGET_CONTEXT n'a pas été créé dans kubeconfig."

  verify_local_cluster_shape
  label_local_cluster_nodes
  validate_lab_topology
}

check_selected_context() {
  if [[ "$CUSTOM_CONTEXT" == "true" ]]; then
    ensure_kubectl
    kube config get-contexts -o name | grep -Fxq "$TARGET_CONTEXT" || die "Le contexte local $TARGET_CONTEXT n'existe pas dans kubeconfig."
  fi
}

stop_one_forward() {
  local name="$1" pid_file pid command_line
  pid_file="$PID_DIR/$name.pid"
  [[ -f "$pid_file" ]] || return 0
  pid="$(cat "$pid_file" 2>/dev/null || true)"

  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    command_line="$(ps -p "$pid" -o args= 2>/dev/null || true)"
    if [[ "$command_line" == *"port-forward"* ]]; then
      kill "$pid" 2>/dev/null || true
      for _ in {1..5}; do
        kill -0 "$pid" 2>/dev/null || break
        sleep 1
      done
      kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
    fi
  fi
  rm -f "$pid_file"
}

stop_forwards() {
  for name in edge frontend keycloak api grafana prometheus; do
    stop_one_forward "$name"
  done
}

show_diagnostics() {
  echo
  echo "État des nœuds :"
  kube get nodes -o wide 2>/dev/null || true

  echo
  echo "URL OIDC publique configurée (aucun secret affiché) :"
  kube -n "$NAMESPACE" get configmap pme-public-urls \
    -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}' 2>/dev/null || true
  echo

  echo
  echo "État des Pods et des Jobs dans $NAMESPACE :"
  kube -n "$NAMESPACE" get pods -o wide 2>/dev/null || true
  kube -n "$NAMESPACE" get jobs 2>/dev/null || true

  echo
  echo "Derniers événements Kubernetes :"
  kube -n "$NAMESPACE" get events --sort-by=.lastTimestamp 2>/dev/null | tail -n 30 || true

  echo
  echo "Journaux ciblés (frontend, Keycloak, API, Prometheus, Traefik) :"
  kube -n "$NAMESPACE" logs deployment/frontend --all-containers=true --tail=80 2>/dev/null || true
  kube -n "$NAMESPACE" logs statefulset/keycloak --all-containers=true --tail=40 2>/dev/null || true
  kube -n "$NAMESPACE" logs deployment/api --all-containers=true --tail=40 2>/dev/null || true
  kube -n "$NAMESPACE" logs deployment/prometheus --all-containers=true --tail=40 2>/dev/null || true
  kube -n kube-system logs deployment/traefik --all-containers=true --tail=40 2>/dev/null || true

  echo
  echo "Journaux des port-forward locaux :"
  local forward_log
  for forward_log in edge keycloak api prometheus grafana; do
    if [[ -f "$LOG_DIR/$forward_log.log" ]]; then
      echo "--- $forward_log ---"
      tail -n 20 "$LOG_DIR/$forward_log.log" 2>/dev/null || true
    fi
  done

  if [[ "$TARGET_CONTEXT" == "$DEFAULT_CONTEXT" ]] && command -v docker >/dev/null 2>&1; then
    echo
    echo "Vérification containerd sur les nœuds K3d :"
    local node
    while IFS= read -r node; do
      if docker exec "$node" /bin/ctr \
        --address /run/k3s/containerd/containerd.sock version 2>&1; then
        echo "containerd OK : $node"
      else
        echo "containerd indisponible : $node"
      fi
    done < <(k3d_expected_nodes)
  fi
}

start_port_forward() {
  local name="$1" service="$2" local_port="$3" target_port="$4" namespace="${5:-$NAMESPACE}" pid_file log_file bind_address pid command_line
  pid_file="$PID_DIR/$name.pid"
  log_file="$LOG_DIR/$name.log"

  stop_one_forward "$name"

  if python3 - "$local_port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
  then
    die "Le port local $local_port est déjà utilisé. Arrête le service qui l'occupe, puis relance le script."
  fi

  bind_address="127.0.0.1"
  if [[ -n "${CODESPACE_NAME-}" ]]; then
    bind_address="0.0.0.0"
  fi

  log "Ouverture du port-forward $service : $local_port -> $target_port"
  nohup "$KUBECTL_BIN" --context "$TARGET_CONTEXT" -n "$namespace" port-forward --address "$bind_address" "svc/$service" "$local_port:$target_port" > "$log_file" 2>&1 < /dev/null &
  pid="$!"
  printf '%s\n' "$pid" > "$pid_file"

  for _ in {1..20}; do
    if ! kill -0 "$pid" 2>/dev/null; then
      cat "$log_file" >&2 || true
      die "Le port-forward $service s'est arrêté prématurément."
    fi
    if python3 - "$local_port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
    then
      return 0
    fi
    sleep 1
  done

  cat "$log_file" >&2 || true
  die "Le port $local_port n'est pas devenu disponible pour $service."
}

wait_for_traefik_addon() {
  local attempt found="false"
  log "Attente de l'installation de l'add-on Traefik par K3s (maximum 5 minutes)"
  for attempt in {1..100}; do
    if kube -n kube-system get deployment traefik >/dev/null 2>&1; then
      found="true"
      break
    fi
    sleep 3
  done

  [[ "$found" == "true" ]] || {
    kube -n kube-system get pods -o wide >&2 || true
    die "Le Deployment Traefik fourni par K3s n'est pas apparu dans kube-system après 5 minutes."
  }

  kube -n kube-system rollout status deployment/traefik --timeout=300s
  kube wait --for=condition=Established crd/middlewares.traefik.io --timeout=120s
  log "Traefik est prêt et ses CRD Middleware sont établies."
}

wait_http() {
  local url="$1"
  for _ in {1..40}; do
    if curl --connect-timeout 3 --max-time 8 --fail --silent "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  die "Le service ne répond pas sur $url."
}

k3d_expected_nodes() {
  local index
  for ((index = 0; index < K3D_SERVERS; index++)); do
    printf 'k3d-%s-server-%s\n' "$CLUSTER_NAME" "$index"
  done
  for ((index = 0; index < K3D_AGENTS; index++)); do
    printf 'k3d-%s-agent-%s\n' "$CLUSTER_NAME" "$index"
  done
}

wait_for_k3d_containerd() {
  local attempt node all_ready
  log "Vérification de containerd sur les $((K3D_SERVERS + K3D_AGENTS)) nœuds K3d"
  for attempt in {1..30}; do
    all_ready="true"
    while IFS= read -r node; do
      if ! docker exec "$node" /bin/ctr \
        --address /run/k3s/containerd/containerd.sock version >/dev/null 2>&1; then
        all_ready="false"
        break
      fi
    done < <(k3d_expected_nodes)

    if [[ "$all_ready" == "true" ]]; then
      log "Containerd répond sur tous les nœuds K3d."
      return 0
    fi
    sleep 2
  done

  echo "ERREUR : containerd ne répond pas sur tous les nœuds après 60 secondes." >&2
  while IFS= read -r node; do
    if docker inspect "$node" >/dev/null 2>&1; then
      docker exec "$node" sh -c 'ps | grep "[c]ontainerd" || true' >&2 || true
    else
      echo "Nœud Docker absent : $node" >&2
    fi
  done < <(k3d_expected_nodes)
  return 1
}

verify_k3d_images_on_all_nodes() {
  local node images image
  while IFS= read -r node; do
    images="$(docker exec "$node" /bin/ctr \
      --address /run/k3s/containerd/containerd.sock \
      --namespace k8s.io images ls 2>&1)" || {
      echo "ERREUR : impossible de lire les images sur $node : $images" >&2
      return 1
    }

    for image in "$API_IMAGE" "$FRONTEND_IMAGE"; do
      if ! grep -Fq "$image" <<< "$images"; then
        echo "ERREUR : image absente sur $node : $image" >&2
        return 1
      fi
    done
    echo "Images API et frontend présentes sur $node."
  done < <(k3d_expected_nodes)
}

import_k3d_images_with_retry() {
  local attempt
  for attempt in 1 2 3; do
    log "Import des images dans K3d (tentative $attempt/3)"
    if "$K3D_BIN" image import --cluster "$CLUSTER_NAME" "$API_IMAGE" "$FRONTEND_IMAGE"; then
      if verify_k3d_images_on_all_nodes; then
        log "Les deux images sont vérifiées sur tous les nœuds K3d."
        return 0
      fi
    else
      echo "L'import K3d a échoué à la tentative $attempt/3." >&2
    fi

    if [[ "$attempt" -lt 3 ]]; then
      log "Attente du runtime containerd avant une nouvelle tentative d'import"
      wait_for_k3d_containerd || true
      sleep "$((attempt * 3))"
    fi
  done

  echo "ERREUR : les images API/frontend n'ont pas pu être importées et vérifiées sur les $((K3D_SERVERS + K3D_AGENTS)) nœuds." >&2
  return 1
}

build_local_application_images() {
  command -v docker >/dev/null 2>&1 || die "Docker est requis pour construire les images locales du projet."
  # Le laboratoire doit tester les images du commit courant, jamais une image distante potentiellement obsolète.
  log "Construction des images API et frontend depuis la branche courante"
  docker build --tag "$API_IMAGE" --file backend/Dockerfile backend
  log "Compilation du frontend statique pour K3d (Vite n'est pas exposé en mode développement)"
  docker build --tag "$FRONTEND_IMAGE" --file frontend/Dockerfile.k8s frontend

  case "$TARGET_CONTEXT" in
    k3d-*)
      [[ -x "$K3D_BIN" ]] || die "Le binaire k3d local est introuvable pour importer les images."
      if [[ "${TARGET_CONTEXT#k3d-}" == "$CLUSTER_NAME" ]]; then
        wait_for_k3d_containerd || die "Containerd n'est pas prêt sur tous les nœuds K3d."
        import_k3d_images_with_retry || die "Échec de l'import vérifié des images K3d."
      else
        "$K3D_BIN" image import --cluster "${TARGET_CONTEXT#k3d-}" "$API_IMAGE" "$FRONTEND_IMAGE"
      fi
      ;;
    kind-*)
      command -v kind >/dev/null 2>&1 || die "kind est requis pour importer les images dans $TARGET_CONTEXT."
      kind load docker-image "$API_IMAGE" "$FRONTEND_IMAGE" --name "${TARGET_CONTEXT#kind-}"
      ;;
    minikube)
      command -v minikube >/dev/null 2>&1 || die "minikube est requis pour importer les images."
      minikube image load "$API_IMAGE"
      minikube image load "$FRONTEND_IMAGE"
      ;;
    *)
      die "Import d'images locales non pris en charge pour le contexte $TARGET_CONTEXT."
      ;;
  esac
  log "Images locales importées : API et frontend issus du code de cette branche."
}

verify_catalogue_and_stock() {
  local products stores paris_id product_id availability
  products="$(curl --fail --silent --show-error "http://127.0.0.1:8000/products")"
  stores="$(curl --fail --silent --show-error "http://127.0.0.1:8000/stores")"

  printf '%s' "$products" | python3 -c 'import json,sys; p=json.load(sys.stdin); expected={f"PME-DEMO-{i:03d}" for i in range(1,7)}; actual={x.get("sku") for x in p}; assert len(p)==6 and actual==expected, f"Catalogue inattendu : {p!r}"; print("Catalogue API : six ouvrages vérifiés.")'
  printf '%s' "$stores" | python3 -c 'import json,sys; s=json.load(sys.stdin); assert len(s)==2 and any(x.get("code")=="DEMO-PARIS" for x in s), f"Magasins inattendus : {s!r}"; print("Magasins : Paris et Lyon vérifiés.")'

  paris_id="$(printf '%s' "$stores" | python3 -c 'import json,sys; print(next(x["id"] for x in json.load(sys.stdin) if x["code"]=="DEMO-PARIS"))')"
  product_id="$(printf '%s' "$products" | python3 -c 'import json,sys; print(next(x["id"] for x in json.load(sys.stdin) if x["sku"]=="PME-DEMO-001"))')"
  availability="$(curl --fail --silent --show-error "http://127.0.0.1:8000/stores/$paris_id/products/$product_id/availability")"
  printf '%s' "$availability" | python3 -c 'import json,sys; a=json.load(sys.stdin); q=a.get("quantity"); assert isinstance(q,int) and q>=0 and a.get("available") is (q>0), f"Disponibilité incohérente : {a!r}"; print("Disponibilité vérifiée (stock Paris : %s, disponible=%s)." % (q, a.get("available")))'

  curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/products" | python3 -c 'import json,sys; p=json.load(sys.stdin); expected={f"PME-DEMO-{i:03d}" for i in range(1,7)}; actual={x.get("sku") for x in p}; assert len(p)==6 and actual==expected, f"Proxy frontend inattendu : {p!r}"; print("Proxy frontend : six produits vérifiés.")'
}

verify_frontend_static_assets() {
  local expected_keycloak_url="$1"
  local expected_frontend_url="$2"
  log "Vérification des fichiers React compilés servis à travers Traefik"
  python3 - "$EDGE_LOCAL_PORT" "$expected_keycloak_url" "$expected_frontend_url" <<'PY'
from html.parser import HTMLParser
from urllib.request import urlopen
import sys

port, expected_keycloak, expected_frontend = sys.argv[1:]
base = f"http://127.0.0.1:{port}"

class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.javascript = []
        self.stylesheets = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "script" and attrs.get("src"):
            self.javascript.append(attrs["src"])
        if tag == "link" and "stylesheet" in attrs.get("rel", "").split():
            if attrs.get("href"):
                self.stylesheets.append(attrs["href"])

with urlopen(base + "/", timeout=10) as response:
    html = response.read().decode("utf-8")
    assert response.status == 200
    assert 'id="root"' in html, "Le point de montage React est absent."
    assert "/src/main.jsx" not in html, "Le frontend servi est encore le serveur Vite de développement."
    assert "/@vite/client" not in html and "/@fs/" not in html, "Un chemin interne Vite est encore publié."

parser = Assets()
parser.feed(html)
javascript = [item for item in parser.javascript if item.startswith("/assets/") and item.endswith(".js")]
stylesheets = [item for item in parser.stylesheets if item.startswith("/assets/") and item.endswith(".css")]
assert javascript, f"Aucun bundle JavaScript compilé trouvé dans index.html : {parser.javascript!r}"

for asset in javascript + stylesheets:
    with urlopen(base + asset, timeout=10) as response:
        payload = response.read()
        content_type = response.headers.get("Content-Type", "").lower()
        assert response.status == 200 and payload, f"Asset vide ou inaccessible : {asset}"
        if asset.endswith(".js"):
            assert "javascript" in content_type, f"Mauvais Content-Type pour {asset}: {content_type}"
            assert b"/@fs/" not in payload, f"Bundle de développement Vite détecté dans {asset}"
        else:
            assert "text/css" in content_type, f"Mauvais Content-Type pour {asset}: {content_type}"

with urlopen(base + "/runtime-config.js", timeout=10) as response:
    runtime_config = response.read().decode("utf-8")
    assert response.status == 200
    assert expected_keycloak in runtime_config, "URL Keycloak runtime différente du ConfigMap."
    assert expected_frontend in runtime_config, "Origine frontend runtime différente du ConfigMap."
    assert '"/api"' in runtime_config, "Base URL de l'API runtime absente."

with urlopen(base + "/healthz", timeout=10) as response:
    assert response.status == 200 and response.read().strip() == b"ok"

print(f"Frontend statique vérifié : {len(javascript)} bundle(s) JS, {len(stylesheets)} feuille(s) CSS, runtime OIDC/API cohérent.")
PY
}

seed_observability_metrics() {
  log "Génération d'un trafic de lecture contrôlé pour les graphiques API"
  for request in {1..30}; do
    curl --fail --silent --show-error "http://127.0.0.1:8000/products" >/dev/null
    curl --fail --silent --show-error "http://127.0.0.1:8000/stores" >/dev/null
  done

  log "Publication de cinq événements de commande via la Transactional Outbox"
  local event_id
  for event in {1..5}; do
    event_id="$(kube -n "$NAMESPACE" exec deployment/api -- python -m app.ops.kafka_outbox_smoke seed | tail -n 1)"
    [[ "$event_id" =~ ^[0-9a-fA-F-]{36}$ ]] || die "L'outil Outbox n'a pas retourné un identifiant d'événement valide."
    kube -n "$NAMESPACE" exec deployment/api -- python -m app.ops.kafka_outbox_smoke verify "$event_id"
  done

  log "Vérification de la découverte de chaque Pod API et consommateur Kafka"
  local targets_response discovery_ready="false"
  for attempt in {1..30}; do
    targets_response="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/targets?state=active" 2>/dev/null || true)"
    if printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
expected = {
    "fastapi": "API",
    "kafka-order-audit-consumer": "consommateur Kafka",
}
for job, label in expected.items():
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    if len(addresses) < 2:
        raise SystemExit(
            f"Prometheus doit scrapper chaque Pod {label} : "
            f"{len(addresses)} cible(s) UP trouvée(s)."
        )
    print(f"Prometheus scrappe {len(addresses)} Pods {label} séparément.")
' >/dev/null 2>&1; then
      discovery_ready="true"
      break
    fi
    sleep 2
  done
  [[ "$discovery_ready" == "true" ]] || {
    printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
for job, label in (("fastapi", "API"), ("kafka-order-audit-consumer", "consommateur Kafka")):
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    print(f"{label} : {len(addresses)} cible(s) Prometheus UP.")
' 2>/dev/null || true
    die "Prometheus n'a pas découvert séparément les deux réplicas API et les deux consommateurs Kafka après 60 secondes."
  }
  printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
for job, label in (("fastapi", "API"), ("kafka-order-audit-consumer", "consommateur Kafka")):
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    print(f"Prometheus scrappe {len(addresses)} Pods {label} séparément.")
'

  log "Attente du scrape Prometheus des cinq événements Kafka"
  local observed="false"
  local metrics_response
  for attempt in {1..30}; do
    metrics_response="$(curl --fail --silent --show-error --get --data-urlencode 'query=sum(pme_order_events_processed_total{job="kafka-order-audit-consumer"})' "http://127.0.0.1:9090/api/v1/query" 2>/dev/null || true)"
    if printf '%s' "$metrics_response" | python3 -c '
import json, sys
rows = json.load(sys.stdin).get("data", {}).get("result", [])
value = sum((float(row["value"][1]) for row in rows), 0.0)
if value < 5:
    raise SystemExit(1)
' >/dev/null 2>&1; then
      observed="true"
      break
    fi
    sleep 2
  done
  [[ "$observed" == "true" ]] || die "Prometheus n'a pas observé les cinq événements traités par Kafka sur l'ensemble des Pods."

  if [[ -n "${CODESPACE_NAME-}" ]]; then
    command -v uv >/dev/null 2>&1 || die "uv est requis dans Codespaces pour exécuter le scénario de refus Keycloak et vérifier Grafana."
    local keycloak_password grafana_password keycloak_public_url
    keycloak_password="$(python3 - "$ROOT_DIR/.local/k8s-demo-secrets.env" KEYCLOAK_ADMIN_PASSWORD <<'PY'
import sys
from pathlib import Path
values = dict(line.split("=", 1) for line in Path(sys.argv[1]).read_text().splitlines() if "=" in line)
print(values.get(sys.argv[2], ""))
PY
)"
    grafana_password="$(python3 - "$ROOT_DIR/.local/k8s-demo-secrets.env" GRAFANA_ADMIN_PASSWORD <<'PY'
import sys
from pathlib import Path
values = dict(line.split("=", 1) for line in Path(sys.argv[1]).read_text().splitlines() if "=" in line)
print(values.get(sys.argv[2], ""))
PY
)"
    [[ -n "$keycloak_password" && -n "$grafana_password" ]] || die "Les secrets Keycloak/Grafana sont absents du fichier local."

    # L'émetteur OIDC doit être l'URL publique réellement publiée par le ConfigMap :
    # HTTPS via le domaine de transfert Codespaces, HTTP localhost en exécution locale.
    # Les opérations d'administration restent sur le port-forward interne.
    keycloak_public_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}')"
    public_frontend_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.FRONTEND_PUBLIC_URL}')"
    public_api_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.API_PUBLIC_URL}')"
    case "$keycloak_public_url" in
      http://*|https://*) ;;
      *) die "URL OIDC publique absente ou invalide dans le ConfigMap pme-public-urls." ;;
    esac

    log "URL OIDC publique détectée pour la sonde : $keycloak_public_url"
    log "Simulation d'une authentification refusée et d'un accès API anonyme"
    KEYCLOAK_ADMIN_PASSWORD="$keycloak_password" \
      PME_EDGE_PORT="$EDGE_LOCAL_PORT" \
      FRONTEND_PUBLIC_URL="$public_frontend_url" \
      API_PUBLIC_URL="$public_api_url" \
      KEYCLOAK_PUBLIC_URL="$keycloak_public_url" \
      KEYCLOAK_INTERNAL_URL="http://127.0.0.1:8081" \
      API_BASE_URL="http://127.0.0.1:8000" \
      PROMETHEUS_URL="http://127.0.0.1:9090" \
      PYTHONPATH="$ROOT_DIR/backend${PYTHONPATH:+:$PYTHONPATH}" \
      uv run --project backend --locked --extra dev python scripts/simulate_keycloak_failed_login.py

    log "Validation des dashboards et requêtes PromQL depuis Grafana"
    GRAFANA_ADMIN_PASSWORD="$grafana_password" \
      GRAFANA_URL="http://127.0.0.1:3000" \
      PROMETHEUS_URL="http://127.0.0.1:9090" \
      uv run --project backend --locked --extra dev python scripts/check_observability_stack.py
  else
    log "Trafic API et événements Kafka préchargés ; la simulation Keycloak/Grafana complète s'exécute dans le Codespace."
  fi
}

print_urls() {
  local frontend keycloak api grafana prometheus
  if [[ -n "${CODESPACE_NAME-}" && -n "${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN-}" ]]; then
    local domain="$GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"
    frontend="https://$CODESPACE_NAME-${EDGE_LOCAL_PORT}.$domain"
    keycloak="https://$CODESPACE_NAME-8081.$domain"
    api="https://$CODESPACE_NAME-8000.$domain"
    grafana="https://$CODESPACE_NAME-3000.$domain"
    prometheus="https://$CODESPACE_NAME-9090.$domain"
  else
    frontend="http://localhost:${EDGE_LOCAL_PORT}"
    keycloak="http://localhost:8081"
    api="http://localhost:8000"
    grafana="http://localhost:3000"
    prometheus="http://localhost:9090"
  fi

  printf '\n=== La Petite Maison de l’Épouvante — laboratoire Kubernetes ===\n'
  printf 'Boutique / entrée Traefik : %s\n' "$frontend"
  printf 'OIDC public (realm pme)   : %s/realms/pme\n' "$frontend"
  printf 'Console Keycloak (privée) : %s/admin/\n' "$keycloak"
  printf 'API publique              : %s/api\n' "$frontend"
  printf 'API directe (privée)      : %s/health\n' "$api"
  printf 'Grafana     : %s (compte admin)\n' "$grafana"
  printf 'Prometheus  : %s\n' "$prometheus"
  printf 'Secrets     : %s/.local/k8s-demo-secrets.env\n' "$ROOT_DIR"
  printf 'Compte client : client-demo (rôle customer)\n'
  printf 'Compte admin métier : admin-demo (rôles customer, admin)\n'
  printf '%s\n' "Comptes métier : grep -E '^(PME_CUSTOMER_PASSWORD|PME_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env"
  printf '%s\n' "Admin Keycloak/Grafana : grep -E '^(KEYCLOAK_ADMIN_PASSWORD|GRAFANA_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env"
  printf 'Logs        : %s\n' "$LOG_DIR"
  printf '\nLes ports Codespaces restent privés par défaut.\n'
  printf 'Pour arrêter les accès et mettre le cluster en pause : bash scripts/k8s-demo.sh stop\n'
}

run_status() {
  ensure_kubectl
  check_selected_context
  log "Contexte Kubernetes : $TARGET_CONTEXT"
  kube get nodes -o wide -L pme.io/role -L topology.kubernetes.io/zone
  kube -n "$NAMESPACE" get pods -o wide
  kube -n "$NAMESPACE" get jobs
}

run_stop() {
  log "Arrêt des port-forward locaux"
  stop_forwards

  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    if [[ -x "$K3D_BIN" ]] && cluster_exists; then
      "$K3D_BIN" cluster stop "$CLUSTER_NAME"
      log "Cluster k3d arrêté. Les données du cluster ne sont pas supprimées."
    else
      log "Aucun cluster k3d $CLUSTER_NAME à arrêter."
    fi
  else
    log "Cluster $TARGET_CONTEXT laissé intact (contexte externe au cluster k3d PME)."
  fi
}

run_up() {
  ensure_kubectl
  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    ensure_cluster
  else
    check_selected_context
    verify_custom_worker_nodes
    log "Réutilisation du cluster local existant : $TARGET_CONTEXT"
  fi

  kube get nodes --request-timeout=30s >/dev/null || die "Le cluster $TARGET_CONTEXT ne répond pas."
  wait_for_traefik_addon
  build_local_application_images
  PATH="$TOOL_BIN:$PATH" PME_EDGE_PORT="$EDGE_LOCAL_PORT" KUBE_CONTEXT="$TARGET_CONTEXT" bash "$ROOT_DIR/scripts/bootstrap-k8s-demo.sh"

  log "Suppression des anciens Jobs ponctuels (migrations et provisionnement idempotents)"
  kube -n "$NAMESPACE" delete job \
    pme-db-migrate \
    pme-keycloak-client-config \
    pme-keycloak-demo-users \
    pme-kafka-init \
    pme-postgres-exporter-init \
    --ignore-not-found

  log "Déploiement Kustomize dans le namespace $NAMESPACE"
  kube apply -k deploy/k8s/overlays/demo

  # Les images locales gardent des tags stables : forcer un nouveau PodTemplate
  # garantit que les Pods réutilisent bien les images fraîchement importées.
  # Tous les processus backend utilisent la même image API (API et workers).
  # Prometheus monte sa configuration avec subPath et doit aussi redémarrer.
  log "Redémarrage contrôlé de Keycloak, de l'API, du frontend, des workers et de Prometheus"
  for deployment in api frontend outbox-relay order-audit-consumer prometheus; do
    kube -n "$NAMESPACE" rollout restart "deployment/$deployment"
  done
  kube -n "$NAMESPACE" rollout restart statefulset/keycloak

  log "Attente de PostgreSQL, Keycloak et Kafka"
  kube -n "$NAMESPACE" rollout status statefulset/postgres --timeout=300s
  kube -n "$NAMESPACE" rollout status statefulset/keycloak --timeout=360s
  kube -n "$NAMESPACE" rollout status statefulset/kafka --timeout=360s

  log "Attente de l'initialisation du compte de métriques PostgreSQL"
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-postgres-exporter-init --timeout=600s

  log "Attente des migrations, de la configuration OIDC et des topics Kafka"
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-db-migrate --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-keycloak-client-config --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-keycloak-demo-users --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-kafka-init --timeout=600s

  log "Attente de l'API, des workers et de la supervision"
  for deployment in api frontend outbox-relay order-audit-consumer postgres-exporter prometheus grafana; do
    kube -n "$NAMESPACE" rollout status "deployment/$deployment" --timeout=360s
  done

  log "Création idempotente des données de démonstration"
  kube -n "$NAMESPACE" exec deployment/api -- python -m app.seed_demo

  local bind_notice
  bind_notice="127.0.0.1"
  if [[ -n "${CODESPACE_NAME-}" ]]; then
    bind_notice="0.0.0.0 (port-forward Codespaces)"
  fi
  log "Démarrage des port-forward sur $bind_notice"
  start_port_forward edge traefik "$EDGE_LOCAL_PORT" 80 kube-system
  start_port_forward keycloak keycloak 8081 8080
  start_port_forward api api 8000 8000
  start_port_forward grafana grafana 3000 3000
  start_port_forward prometheus prometheus 9090 9090

  log "Contrôles HTTP et vérification du catalogue"
  wait_http "http://127.0.0.1:8000/ready"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/runtime-config.js"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/healthz"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/realms/pme/.well-known/openid-configuration"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html"
  wait_http "http://127.0.0.1:3000/api/health"
  wait_http "http://127.0.0.1:9090/-/ready"

  log "Vérification de l'entrée Traefik, des en-têtes et des refus d'accès"
  public_oidc_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}')"
  public_frontend_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls -o jsonpath='{.data.FRONTEND_PUBLIC_URL}')"
  verify_frontend_static_assets "$public_oidc_url" "$public_frontend_url"
  edge_discovery="$(curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/realms/pme/.well-known/openid-configuration")"
  printf '%s' "$edge_discovery" | python3 -c 'import json,sys; d=json.load(sys.stdin); expected=sys.argv[1]+"/realms/pme"; assert d.get("issuer")==expected, f"Issuer OIDC inattendu : {d.get(chr(105)+chr(115)+chr(115)+chr(117)+chr(101)+chr(114))!r}, attendu {expected!r}"; print("Issuer OIDC public confirmé derrière Traefik.")' "$public_oidc_url"
  edge_headers="$(curl --silent --show-error --head "http://127.0.0.1:${EDGE_LOCAL_PORT}/")"
  silent_sso_headers="$(curl --silent --show-error --head "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html")"
  printf '%s' "$silent_sso_headers" | grep -iq '^X-Frame-Options: SAMEORIGIN' || die "Le callback OIDC silencieux doit autoriser uniquement l'intégration same-origin."
  printf '%s' "$silent_sso_headers" | grep -iq '^X-Content-Type-Options: nosniff' || die "L'en-tête nosniff est absent du callback OIDC silencieux."
  printf '%s' "$silent_sso_headers" | grep -Fiq "Content-Security-Policy: default-src 'none'; script-src 'unsafe-inline'; frame-ancestors 'self'; base-uri 'none'" || die "La CSP restrictive du callback OIDC silencieux est absente."
  curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html" | grep -Fq 'parent.postMessage(location.href, location.origin)' || die "Le callback OIDC silencieux servi par le frontend est incomplet."
  for header in "Strict-Transport-Security:" "X-Content-Type-Options: nosniff" "X-Frame-Options: DENY" "Referrer-Policy: strict-origin-when-cross-origin"; do
    printf '%s' "$edge_headers" | grep -iq "$header" || die "En-tête de sécurité absent de la réponse Traefik : $header"
  done
  api_denial="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/auth/me" || true)"
  [[ "$api_denial" == "401" ]] || die "La route API via Traefik devait refuser l'accès anonyme avec HTTP 401, reçu $api_denial."
  admin_denial="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/admin/products?limit=100" || true)"
  [[ "$admin_denial" == "401" ]] || die "La route administrative API devait refuser l'accès anonyme avec HTTP 401, reçu $admin_denial."
  admin_console_code="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/admin/realms/master" || true)"
  [[ "$admin_console_code" == "404" ]] || die "Le chemin Keycloak /admin doit rester non routé par Traefik (HTTP 404 attendu, reçu $admin_console_code)."
  log "Traefik : OIDC public, API protégée (401), console Keycloak non routée et en-têtes de sécurité confirmés."

  log "Vérification des cibles Prometheus, de PostgreSQL et des alertes"
  local targets_json query_json rules_json
  local prometheus_ready="false"
  for attempt in {1..30}; do
    targets_json="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/targets?state=active" 2>/dev/null || true)"
    if [[ -n "$targets_json" ]] && printf '%s' "$targets_json" | python3 -c '
import json, sys
data = json.load(sys.stdin)["data"]["activeTargets"]
expected = {"fastapi", "postgres", "keycloak", "kafka-order-audit-consumer"}
states = {target["labels"].get("job"): target["health"] for target in data}
missing = expected - set(states)
down = {name: states.get(name) for name in expected if states.get(name) != "up"}
if missing or down:
    raise SystemExit(f"Cibles manquantes={sorted(missing)}, indisponibles={down}")
' >/dev/null 2>&1; then
      query_json="$(curl --fail --silent --show-error --get --data-urlencode 'query=pg_up' "http://127.0.0.1:9090/api/v1/query" 2>/dev/null || true)"
      if [[ -n "$query_json" ]] && printf '%s' "$query_json" | python3 -c '
import json, sys
results = json.load(sys.stdin).get("data", {}).get("result", [])
values = [
    float(item["value"][1])
    for item in results
    if isinstance(item.get("value"), list) and len(item["value"]) == 2
]
if not any(value == 1.0 for value in values):
    raise SystemExit("La métrique pg_up ne confirme pas une connexion PostgreSQL valide.")
' >/dev/null 2>&1; then
        rules_json="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/rules?type=alert" 2>/dev/null || true)"
        if [[ -n "$rules_json" ]] && printf '%s' "$rules_json" | python3 -c '
import json, sys
groups = json.load(sys.stdin).get("data", {}).get("groups", [])
names = {rule.get("name") for group in groups for rule in group.get("rules", [])}
required = {"PmeScrapeTargetDown", "PmePostgresUnavailable", "PmeKafkaOrderConsumerDeadLettered"}
missing = required - names
if missing:
    raise SystemExit(f"Règles Prometheus absentes : {sorted(missing)}")
' >/dev/null 2>&1; then
          prometheus_ready="true"
          break
        fi
      fi
    fi
    sleep 2
  done
  [[ "$prometheus_ready" == "true" ]] || die "Prometheus n'a pas rendu UP les quatre cibles, confirmé pg_up=1 et chargé les alertes dans les 60 secondes."
  log "Prometheus : 4 cibles métier UP, PostgreSQL joignable et règles d'alerte chargées."

  local keycloak_code
  keycloak_code="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:8081/realms/pme/.well-known/openid-configuration" || true)"
  case "$keycloak_code" in
    200|301|302|303|307|308) log "Endpoint OIDC Keycloak joignable (HTTP $keycloak_code)" ;;
    *) die "Endpoint OIDC Keycloak non disponible (HTTP $keycloak_code)." ;;
  esac

  verify_catalogue_and_stock
  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    seed_observability_metrics
  log "Vérification finale de la topologie, du quorum etcd et du placement des workloads"
    validate_lab_topology --namespace "$NAMESPACE"
  fi
  kube -n "$NAMESPACE" get pods -o wide
  print_urls
}

case "$ACTION" in
  status)
    run_status
    ;;
  stop)
    run_stop
    ;;
  up)
    trap 'rc=$?; if [[ "$rc" -ne 0 ]]; then echo; echo "Le déploiement a échoué. Diagnostic Kubernetes :" >&2; show_diagnostics >&2; fi' EXIT
    run_up
    trap - EXIT
    ;;
esac
\n'* ]]; then
        missing="${missing}${node#node/} "
      fi
    done

    if [[ -z "$missing" && "$actual_count" -eq "$expected_count" ]]; then
      log "Les $expected_count nœuds K3d attendus sont enregistrés dans Kubernetes."
      return 0
    fi

    if [[ "$attempt" -lt 20 ]]; then
      sleep 2
    fi
  done

  die "Le cluster K3d pme-demo n'a pas atteint la topologie attendue après la fenêtre d'attente (3 serveurs + $K3D_AGENTS agents ; $actual_count nœuds observés). Nœuds manquants : ${missing:-aucun}. Nœuds détectés : ${node_names//

label_local_cluster_nodes() {
  local index zone node
  for ((index = 0; index < K3D_SERVERS; index++)); do
    node="k3d-${CLUSTER_NAME}-server-${index}"
    zone="lab-zone-$((index + 1))"
    kube label node "$node" \
      pme.io/role=control-plane \
      topology.kubernetes.io/zone="$zone" --overwrite
  done

  for ((index = 0; index < K3D_AGENTS; index++)); do
    node="k3d-${CLUSTER_NAME}-agent-${index}"
    zone="lab-zone-$((index % 3 + 1))"
    kube label node "$node" \
      pme.io/role=worker \
      topology.kubernetes.io/zone="$zone" --overwrite
  done
}

validate_lab_topology() {
  PATH="$TOOL_BIN:$PATH" python3 "$ROOT_DIR/scripts/check_k3d_lab_topology.py" \
    --context "$TARGET_CONTEXT" \
    --expected-servers "$K3D_SERVERS" \
    --expected-agents "$K3D_AGENTS" "$@"
}

verify_custom_worker_nodes() {
  local workers
  workers="$(kube get nodes -l pme.io/role=worker -o name)"
  [[ -n "$workers" ]] || die "Le contexte local personnalisé doit avoir au moins un nœud portant pme.io/role=worker avant d'utiliser l'overlay de démonstration."
}

cluster_exists() {
  "$K3D_BIN" cluster list 2>/dev/null | awk -v cluster="$CLUSTER_NAME" '$1 == cluster { found=1 } END { exit !found }'
}

ensure_cluster() {
  ensure_k3d
  command -v docker >/dev/null 2>&1 || die "Docker CLI introuvable dans ce Codespace."
  docker info >/dev/null 2>&1 || die "Le moteur Docker n'est pas disponible. Vérifie que le Codespace a bien son moteur Docker."

  if cluster_exists; then
    log "Réutilisation du cluster K3d unique $CLUSTER_NAME"
    "$K3D_BIN" cluster start "$CLUSTER_NAME"
  else
    log "Création du cluster K3d $CLUSTER_NAME : $K3D_SERVERS serveurs etcd + $K3D_AGENTS agents"
    "$K3D_BIN" cluster create "$CLUSTER_NAME" \
      --image "$K3S_IMAGE" \
      --servers "$K3D_SERVERS" \
      --agents "$K3D_AGENTS" \
      --subnet auto \
      --wait --timeout 600s \
      --kubeconfig-update-default --kubeconfig-switch-context=false
  fi

  "$K3D_BIN" kubeconfig merge "$CLUSTER_NAME" --kubeconfig-merge-default --kubeconfig-switch-context=false >/dev/null
  kube config get-contexts -o name | grep -Fxq "$TARGET_CONTEXT" || die "Le contexte $TARGET_CONTEXT n'a pas été créé dans kubeconfig."

  verify_local_cluster_shape
  label_local_cluster_nodes
  validate_lab_topology
}

check_selected_context() {
  if [[ "$CUSTOM_CONTEXT" == "true" ]]; then
    ensure_kubectl
    kube config get-contexts -o name | grep -Fxq "$TARGET_CONTEXT" || die "Le contexte local $TARGET_CONTEXT n'existe pas dans kubeconfig."
  fi
}

stop_one_forward() {
  local name="$1" pid_file pid command_line
  pid_file="$PID_DIR/$name.pid"
  [[ -f "$pid_file" ]] || return 0
  pid="$(cat "$pid_file" 2>/dev/null || true)"

  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    command_line="$(ps -p "$pid" -o args= 2>/dev/null || true)"
    if [[ "$command_line" == *"port-forward"* ]]; then
      kill "$pid" 2>/dev/null || true
      for _ in {1..5}; do
        kill -0 "$pid" 2>/dev/null || break
        sleep 1
      done
      kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
    fi
  fi
  rm -f "$pid_file"
}

stop_forwards() {
  for name in edge frontend keycloak api grafana prometheus; do
    stop_one_forward "$name"
  done
}

show_diagnostics() {
  echo
  echo "État des nœuds :"
  kube get nodes -o wide 2>/dev/null || true

  echo
  echo "URL OIDC publique configurée (aucun secret affiché) :"
  kube -n "$NAMESPACE" get configmap pme-public-urls \
    -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}' 2>/dev/null || true
  echo

  echo
  echo "État des Pods et des Jobs dans $NAMESPACE :"
  kube -n "$NAMESPACE" get pods -o wide 2>/dev/null || true
  kube -n "$NAMESPACE" get jobs 2>/dev/null || true

  echo
  echo "Derniers événements Kubernetes :"
  kube -n "$NAMESPACE" get events --sort-by=.lastTimestamp 2>/dev/null | tail -n 30 || true

  echo
  echo "Journaux ciblés (frontend, Keycloak, API, Prometheus, Traefik) :"
  kube -n "$NAMESPACE" logs deployment/frontend --all-containers=true --tail=80 2>/dev/null || true
  kube -n "$NAMESPACE" logs statefulset/keycloak --all-containers=true --tail=40 2>/dev/null || true
  kube -n "$NAMESPACE" logs deployment/api --all-containers=true --tail=40 2>/dev/null || true
  kube -n "$NAMESPACE" logs deployment/prometheus --all-containers=true --tail=40 2>/dev/null || true
  kube -n kube-system logs deployment/traefik --all-containers=true --tail=40 2>/dev/null || true

  echo
  echo "Journaux des port-forward locaux :"
  local forward_log
  for forward_log in edge keycloak api prometheus grafana; do
    if [[ -f "$LOG_DIR/$forward_log.log" ]]; then
      echo "--- $forward_log ---"
      tail -n 20 "$LOG_DIR/$forward_log.log" 2>/dev/null || true
    fi
  done

  if [[ "$TARGET_CONTEXT" == "$DEFAULT_CONTEXT" ]] && command -v docker >/dev/null 2>&1; then
    echo
    echo "Vérification containerd sur les nœuds K3d :"
    local node
    while IFS= read -r node; do
      if docker exec "$node" /bin/ctr \
        --address /run/k3s/containerd/containerd.sock version 2>&1; then
        echo "containerd OK : $node"
      else
        echo "containerd indisponible : $node"
      fi
    done < <(k3d_expected_nodes)
  fi
}

start_port_forward() {
  local name="$1" service="$2" local_port="$3" target_port="$4" namespace="${5:-$NAMESPACE}" pid_file log_file bind_address pid command_line
  pid_file="$PID_DIR/$name.pid"
  log_file="$LOG_DIR/$name.log"

  stop_one_forward "$name"

  if python3 - "$local_port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
  then
    die "Le port local $local_port est déjà utilisé. Arrête le service qui l'occupe, puis relance le script."
  fi

  bind_address="127.0.0.1"
  if [[ -n "${CODESPACE_NAME-}" ]]; then
    bind_address="0.0.0.0"
  fi

  log "Ouverture du port-forward $service : $local_port -> $target_port"
  nohup "$KUBECTL_BIN" --context "$TARGET_CONTEXT" -n "$namespace" port-forward --address "$bind_address" "svc/$service" "$local_port:$target_port" > "$log_file" 2>&1 < /dev/null &
  pid="$!"
  printf '%s\n' "$pid" > "$pid_file"

  for _ in {1..20}; do
    if ! kill -0 "$pid" 2>/dev/null; then
      cat "$log_file" >&2 || true
      die "Le port-forward $service s'est arrêté prématurément."
    fi
    if python3 - "$local_port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
    then
      return 0
    fi
    sleep 1
  done

  cat "$log_file" >&2 || true
  die "Le port $local_port n'est pas devenu disponible pour $service."
}

wait_for_traefik_addon() {
  local attempt found="false"
  log "Attente de l'installation de l'add-on Traefik par K3s (maximum 5 minutes)"
  for attempt in {1..100}; do
    if kube -n kube-system get deployment traefik >/dev/null 2>&1; then
      found="true"
      break
    fi
    sleep 3
  done

  [[ "$found" == "true" ]] || {
    kube -n kube-system get pods -o wide >&2 || true
    die "Le Deployment Traefik fourni par K3s n'est pas apparu dans kube-system après 5 minutes."
  }

  kube -n kube-system rollout status deployment/traefik --timeout=300s
  kube wait --for=condition=Established crd/middlewares.traefik.io --timeout=120s
  log "Traefik est prêt et ses CRD Middleware sont établies."
}

wait_http() {
  local url="$1"
  for _ in {1..40}; do
    if curl --connect-timeout 3 --max-time 8 --fail --silent "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  die "Le service ne répond pas sur $url."
}

k3d_expected_nodes() {
  local index
  for ((index = 0; index < K3D_SERVERS; index++)); do
    printf 'k3d-%s-server-%s\n' "$CLUSTER_NAME" "$index"
  done
  for ((index = 0; index < K3D_AGENTS; index++)); do
    printf 'k3d-%s-agent-%s\n' "$CLUSTER_NAME" "$index"
  done
}

wait_for_k3d_containerd() {
  local attempt node all_ready
  log "Vérification de containerd sur les $((K3D_SERVERS + K3D_AGENTS)) nœuds K3d"
  for attempt in {1..30}; do
    all_ready="true"
    while IFS= read -r node; do
      if ! docker exec "$node" /bin/ctr \
        --address /run/k3s/containerd/containerd.sock version >/dev/null 2>&1; then
        all_ready="false"
        break
      fi
    done < <(k3d_expected_nodes)

    if [[ "$all_ready" == "true" ]]; then
      log "Containerd répond sur tous les nœuds K3d."
      return 0
    fi
    sleep 2
  done

  echo "ERREUR : containerd ne répond pas sur tous les nœuds après 60 secondes." >&2
  while IFS= read -r node; do
    if docker inspect "$node" >/dev/null 2>&1; then
      docker exec "$node" sh -c 'ps | grep "[c]ontainerd" || true' >&2 || true
    else
      echo "Nœud Docker absent : $node" >&2
    fi
  done < <(k3d_expected_nodes)
  return 1
}

verify_k3d_images_on_all_nodes() {
  local node images image
  while IFS= read -r node; do
    images="$(docker exec "$node" /bin/ctr \
      --address /run/k3s/containerd/containerd.sock \
      --namespace k8s.io images ls 2>&1)" || {
      echo "ERREUR : impossible de lire les images sur $node : $images" >&2
      return 1
    }

    for image in "$API_IMAGE" "$FRONTEND_IMAGE"; do
      if ! grep -Fq "$image" <<< "$images"; then
        echo "ERREUR : image absente sur $node : $image" >&2
        return 1
      fi
    done
    echo "Images API et frontend présentes sur $node."
  done < <(k3d_expected_nodes)
}

import_k3d_images_with_retry() {
  local attempt
  for attempt in 1 2 3; do
    log "Import des images dans K3d (tentative $attempt/3)"
    if "$K3D_BIN" image import --cluster "$CLUSTER_NAME" "$API_IMAGE" "$FRONTEND_IMAGE"; then
      if verify_k3d_images_on_all_nodes; then
        log "Les deux images sont vérifiées sur tous les nœuds K3d."
        return 0
      fi
    else
      echo "L'import K3d a échoué à la tentative $attempt/3." >&2
    fi

    if [[ "$attempt" -lt 3 ]]; then
      log "Attente du runtime containerd avant une nouvelle tentative d'import"
      wait_for_k3d_containerd || true
      sleep "$((attempt * 3))"
    fi
  done

  echo "ERREUR : les images API/frontend n'ont pas pu être importées et vérifiées sur les $((K3D_SERVERS + K3D_AGENTS)) nœuds." >&2
  return 1
}

build_local_application_images() {
  command -v docker >/dev/null 2>&1 || die "Docker est requis pour construire les images locales du projet."
  # Le laboratoire doit tester les images du commit courant, jamais une image distante potentiellement obsolète.
  log "Construction des images API et frontend depuis la branche courante"
  docker build --tag "$API_IMAGE" --file backend/Dockerfile backend
  log "Compilation du frontend statique pour K3d (Vite n'est pas exposé en mode développement)"
  docker build --tag "$FRONTEND_IMAGE" --file frontend/Dockerfile.k8s frontend

  case "$TARGET_CONTEXT" in
    k3d-*)
      [[ -x "$K3D_BIN" ]] || die "Le binaire k3d local est introuvable pour importer les images."
      if [[ "${TARGET_CONTEXT#k3d-}" == "$CLUSTER_NAME" ]]; then
        wait_for_k3d_containerd || die "Containerd n'est pas prêt sur tous les nœuds K3d."
        import_k3d_images_with_retry || die "Échec de l'import vérifié des images K3d."
      else
        "$K3D_BIN" image import --cluster "${TARGET_CONTEXT#k3d-}" "$API_IMAGE" "$FRONTEND_IMAGE"
      fi
      ;;
    kind-*)
      command -v kind >/dev/null 2>&1 || die "kind est requis pour importer les images dans $TARGET_CONTEXT."
      kind load docker-image "$API_IMAGE" "$FRONTEND_IMAGE" --name "${TARGET_CONTEXT#kind-}"
      ;;
    minikube)
      command -v minikube >/dev/null 2>&1 || die "minikube est requis pour importer les images."
      minikube image load "$API_IMAGE"
      minikube image load "$FRONTEND_IMAGE"
      ;;
    *)
      die "Import d'images locales non pris en charge pour le contexte $TARGET_CONTEXT."
      ;;
  esac
  log "Images locales importées : API et frontend issus du code de cette branche."
}

verify_catalogue_and_stock() {
  local products stores paris_id product_id availability
  products="$(curl --fail --silent --show-error "http://127.0.0.1:8000/products")"
  stores="$(curl --fail --silent --show-error "http://127.0.0.1:8000/stores")"

  printf '%s' "$products" | python3 -c 'import json,sys; p=json.load(sys.stdin); expected={f"PME-DEMO-{i:03d}" for i in range(1,7)}; actual={x.get("sku") for x in p}; assert len(p)==6 and actual==expected, f"Catalogue inattendu : {p!r}"; print("Catalogue API : six ouvrages vérifiés.")'
  printf '%s' "$stores" | python3 -c 'import json,sys; s=json.load(sys.stdin); assert len(s)==2 and any(x.get("code")=="DEMO-PARIS" for x in s), f"Magasins inattendus : {s!r}"; print("Magasins : Paris et Lyon vérifiés.")'

  paris_id="$(printf '%s' "$stores" | python3 -c 'import json,sys; print(next(x["id"] for x in json.load(sys.stdin) if x["code"]=="DEMO-PARIS"))')"
  product_id="$(printf '%s' "$products" | python3 -c 'import json,sys; print(next(x["id"] for x in json.load(sys.stdin) if x["sku"]=="PME-DEMO-001"))')"
  availability="$(curl --fail --silent --show-error "http://127.0.0.1:8000/stores/$paris_id/products/$product_id/availability")"
  printf '%s' "$availability" | python3 -c 'import json,sys; a=json.load(sys.stdin); q=a.get("quantity"); assert isinstance(q,int) and q>=0 and a.get("available") is (q>0), f"Disponibilité incohérente : {a!r}"; print("Disponibilité vérifiée (stock Paris : %s, disponible=%s)." % (q, a.get("available")))'

  curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/products" | python3 -c 'import json,sys; p=json.load(sys.stdin); expected={f"PME-DEMO-{i:03d}" for i in range(1,7)}; actual={x.get("sku") for x in p}; assert len(p)==6 and actual==expected, f"Proxy frontend inattendu : {p!r}"; print("Proxy frontend : six produits vérifiés.")'
}

verify_frontend_static_assets() {
  local expected_keycloak_url="$1"
  local expected_frontend_url="$2"
  log "Vérification des fichiers React compilés servis à travers Traefik"
  python3 - "$EDGE_LOCAL_PORT" "$expected_keycloak_url" "$expected_frontend_url" <<'PY'
from html.parser import HTMLParser
from urllib.request import urlopen
import sys

port, expected_keycloak, expected_frontend = sys.argv[1:]
base = f"http://127.0.0.1:{port}"

class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.javascript = []
        self.stylesheets = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "script" and attrs.get("src"):
            self.javascript.append(attrs["src"])
        if tag == "link" and "stylesheet" in attrs.get("rel", "").split():
            if attrs.get("href"):
                self.stylesheets.append(attrs["href"])

with urlopen(base + "/", timeout=10) as response:
    html = response.read().decode("utf-8")
    assert response.status == 200
    assert 'id="root"' in html, "Le point de montage React est absent."
    assert "/src/main.jsx" not in html, "Le frontend servi est encore le serveur Vite de développement."
    assert "/@vite/client" not in html and "/@fs/" not in html, "Un chemin interne Vite est encore publié."

parser = Assets()
parser.feed(html)
javascript = [item for item in parser.javascript if item.startswith("/assets/") and item.endswith(".js")]
stylesheets = [item for item in parser.stylesheets if item.startswith("/assets/") and item.endswith(".css")]
assert javascript, f"Aucun bundle JavaScript compilé trouvé dans index.html : {parser.javascript!r}"

for asset in javascript + stylesheets:
    with urlopen(base + asset, timeout=10) as response:
        payload = response.read()
        content_type = response.headers.get("Content-Type", "").lower()
        assert response.status == 200 and payload, f"Asset vide ou inaccessible : {asset}"
        if asset.endswith(".js"):
            assert "javascript" in content_type, f"Mauvais Content-Type pour {asset}: {content_type}"
            assert b"/@fs/" not in payload, f"Bundle de développement Vite détecté dans {asset}"
        else:
            assert "text/css" in content_type, f"Mauvais Content-Type pour {asset}: {content_type}"

with urlopen(base + "/runtime-config.js", timeout=10) as response:
    runtime_config = response.read().decode("utf-8")
    assert response.status == 200
    assert expected_keycloak in runtime_config, "URL Keycloak runtime différente du ConfigMap."
    assert expected_frontend in runtime_config, "Origine frontend runtime différente du ConfigMap."
    assert '"/api"' in runtime_config, "Base URL de l'API runtime absente."

with urlopen(base + "/healthz", timeout=10) as response:
    assert response.status == 200 and response.read().strip() == b"ok"

print(f"Frontend statique vérifié : {len(javascript)} bundle(s) JS, {len(stylesheets)} feuille(s) CSS, runtime OIDC/API cohérent.")
PY
}

seed_observability_metrics() {
  log "Génération d'un trafic de lecture contrôlé pour les graphiques API"
  for request in {1..30}; do
    curl --fail --silent --show-error "http://127.0.0.1:8000/products" >/dev/null
    curl --fail --silent --show-error "http://127.0.0.1:8000/stores" >/dev/null
  done

  log "Publication de cinq événements de commande via la Transactional Outbox"
  local event_id
  for event in {1..5}; do
    event_id="$(kube -n "$NAMESPACE" exec deployment/api -- python -m app.ops.kafka_outbox_smoke seed | tail -n 1)"
    [[ "$event_id" =~ ^[0-9a-fA-F-]{36}$ ]] || die "L'outil Outbox n'a pas retourné un identifiant d'événement valide."
    kube -n "$NAMESPACE" exec deployment/api -- python -m app.ops.kafka_outbox_smoke verify "$event_id"
  done

  log "Vérification de la découverte de chaque Pod API et consommateur Kafka"
  local targets_response discovery_ready="false"
  for attempt in {1..30}; do
    targets_response="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/targets?state=active" 2>/dev/null || true)"
    if printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
expected = {
    "fastapi": "API",
    "kafka-order-audit-consumer": "consommateur Kafka",
}
for job, label in expected.items():
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    if len(addresses) < 2:
        raise SystemExit(
            f"Prometheus doit scrapper chaque Pod {label} : "
            f"{len(addresses)} cible(s) UP trouvée(s)."
        )
    print(f"Prometheus scrappe {len(addresses)} Pods {label} séparément.")
' >/dev/null 2>&1; then
      discovery_ready="true"
      break
    fi
    sleep 2
  done
  [[ "$discovery_ready" == "true" ]] || {
    printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
for job, label in (("fastapi", "API"), ("kafka-order-audit-consumer", "consommateur Kafka")):
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    print(f"{label} : {len(addresses)} cible(s) Prometheus UP.")
' 2>/dev/null || true
    die "Prometheus n'a pas découvert séparément les deux réplicas API et les deux consommateurs Kafka après 60 secondes."
  }
  printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
for job, label in (("fastapi", "API"), ("kafka-order-audit-consumer", "consommateur Kafka")):
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    print(f"Prometheus scrappe {len(addresses)} Pods {label} séparément.")
'

  log "Attente du scrape Prometheus des cinq événements Kafka"
  local observed="false"
  local metrics_response
  for attempt in {1..30}; do
    metrics_response="$(curl --fail --silent --show-error --get --data-urlencode 'query=sum(pme_order_events_processed_total{job="kafka-order-audit-consumer"})' "http://127.0.0.1:9090/api/v1/query" 2>/dev/null || true)"
    if printf '%s' "$metrics_response" | python3 -c '
import json, sys
rows = json.load(sys.stdin).get("data", {}).get("result", [])
value = sum((float(row["value"][1]) for row in rows), 0.0)
if value < 5:
    raise SystemExit(1)
' >/dev/null 2>&1; then
      observed="true"
      break
    fi
    sleep 2
  done
  [[ "$observed" == "true" ]] || die "Prometheus n'a pas observé les cinq événements traités par Kafka sur l'ensemble des Pods."

  if [[ -n "${CODESPACE_NAME-}" ]]; then
    command -v uv >/dev/null 2>&1 || die "uv est requis dans Codespaces pour exécuter le scénario de refus Keycloak et vérifier Grafana."
    local keycloak_password grafana_password keycloak_public_url
    keycloak_password="$(python3 - "$ROOT_DIR/.local/k8s-demo-secrets.env" KEYCLOAK_ADMIN_PASSWORD <<'PY'
import sys
from pathlib import Path
values = dict(line.split("=", 1) for line in Path(sys.argv[1]).read_text().splitlines() if "=" in line)
print(values.get(sys.argv[2], ""))
PY
)"
    grafana_password="$(python3 - "$ROOT_DIR/.local/k8s-demo-secrets.env" GRAFANA_ADMIN_PASSWORD <<'PY'
import sys
from pathlib import Path
values = dict(line.split("=", 1) for line in Path(sys.argv[1]).read_text().splitlines() if "=" in line)
print(values.get(sys.argv[2], ""))
PY
)"
    [[ -n "$keycloak_password" && -n "$grafana_password" ]] || die "Les secrets Keycloak/Grafana sont absents du fichier local."

    # L'émetteur OIDC doit être l'URL publique réellement publiée par le ConfigMap :
    # HTTPS via le domaine de transfert Codespaces, HTTP localhost en exécution locale.
    # Les opérations d'administration restent sur le port-forward interne.
    keycloak_public_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}')"
    public_frontend_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.FRONTEND_PUBLIC_URL}')"
    public_api_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.API_PUBLIC_URL}')"
    case "$keycloak_public_url" in
      http://*|https://*) ;;
      *) die "URL OIDC publique absente ou invalide dans le ConfigMap pme-public-urls." ;;
    esac

    log "URL OIDC publique détectée pour la sonde : $keycloak_public_url"
    log "Simulation d'une authentification refusée et d'un accès API anonyme"
    KEYCLOAK_ADMIN_PASSWORD="$keycloak_password" \
      PME_EDGE_PORT="$EDGE_LOCAL_PORT" \
      FRONTEND_PUBLIC_URL="$public_frontend_url" \
      API_PUBLIC_URL="$public_api_url" \
      KEYCLOAK_PUBLIC_URL="$keycloak_public_url" \
      KEYCLOAK_INTERNAL_URL="http://127.0.0.1:8081" \
      API_BASE_URL="http://127.0.0.1:8000" \
      PROMETHEUS_URL="http://127.0.0.1:9090" \
      PYTHONPATH="$ROOT_DIR/backend${PYTHONPATH:+:$PYTHONPATH}" \
      uv run --project backend --locked --extra dev python scripts/simulate_keycloak_failed_login.py

    log "Validation des dashboards et requêtes PromQL depuis Grafana"
    GRAFANA_ADMIN_PASSWORD="$grafana_password" \
      GRAFANA_URL="http://127.0.0.1:3000" \
      PROMETHEUS_URL="http://127.0.0.1:9090" \
      uv run --project backend --locked --extra dev python scripts/check_observability_stack.py
  else
    log "Trafic API et événements Kafka préchargés ; la simulation Keycloak/Grafana complète s'exécute dans le Codespace."
  fi
}

print_urls() {
  local frontend keycloak api grafana prometheus
  if [[ -n "${CODESPACE_NAME-}" && -n "${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN-}" ]]; then
    local domain="$GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"
    frontend="https://$CODESPACE_NAME-${EDGE_LOCAL_PORT}.$domain"
    keycloak="https://$CODESPACE_NAME-8081.$domain"
    api="https://$CODESPACE_NAME-8000.$domain"
    grafana="https://$CODESPACE_NAME-3000.$domain"
    prometheus="https://$CODESPACE_NAME-9090.$domain"
  else
    frontend="http://localhost:${EDGE_LOCAL_PORT}"
    keycloak="http://localhost:8081"
    api="http://localhost:8000"
    grafana="http://localhost:3000"
    prometheus="http://localhost:9090"
  fi

  printf '\n=== La Petite Maison de l’Épouvante — laboratoire Kubernetes ===\n'
  printf 'Boutique / entrée Traefik : %s\n' "$frontend"
  printf 'OIDC public (realm pme)   : %s/realms/pme\n' "$frontend"
  printf 'Console Keycloak (privée) : %s/admin/\n' "$keycloak"
  printf 'API publique              : %s/api\n' "$frontend"
  printf 'API directe (privée)      : %s/health\n' "$api"
  printf 'Grafana     : %s (compte admin)\n' "$grafana"
  printf 'Prometheus  : %s\n' "$prometheus"
  printf 'Secrets     : %s/.local/k8s-demo-secrets.env\n' "$ROOT_DIR"
  printf 'Compte client : client-demo (rôle customer)\n'
  printf 'Compte admin métier : admin-demo (rôles customer, admin)\n'
  printf '%s\n' "Comptes métier : grep -E '^(PME_CUSTOMER_PASSWORD|PME_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env"
  printf '%s\n' "Admin Keycloak/Grafana : grep -E '^(KEYCLOAK_ADMIN_PASSWORD|GRAFANA_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env"
  printf 'Logs        : %s\n' "$LOG_DIR"
  printf '\nLes ports Codespaces restent privés par défaut.\n'
  printf 'Pour arrêter les accès et mettre le cluster en pause : bash scripts/k8s-demo.sh stop\n'
}

run_status() {
  ensure_kubectl
  check_selected_context
  log "Contexte Kubernetes : $TARGET_CONTEXT"
  kube get nodes -o wide -L pme.io/role -L topology.kubernetes.io/zone
  kube -n "$NAMESPACE" get pods -o wide
  kube -n "$NAMESPACE" get jobs
}

run_stop() {
  log "Arrêt des port-forward locaux"
  stop_forwards

  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    if [[ -x "$K3D_BIN" ]] && cluster_exists; then
      "$K3D_BIN" cluster stop "$CLUSTER_NAME"
      log "Cluster k3d arrêté. Les données du cluster ne sont pas supprimées."
    else
      log "Aucun cluster k3d $CLUSTER_NAME à arrêter."
    fi
  else
    log "Cluster $TARGET_CONTEXT laissé intact (contexte externe au cluster k3d PME)."
  fi
}

run_up() {
  ensure_kubectl
  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    ensure_cluster
  else
    check_selected_context
    verify_custom_worker_nodes
    log "Réutilisation du cluster local existant : $TARGET_CONTEXT"
  fi

  kube get nodes --request-timeout=30s >/dev/null || die "Le cluster $TARGET_CONTEXT ne répond pas."
  wait_for_traefik_addon
  build_local_application_images
  PATH="$TOOL_BIN:$PATH" PME_EDGE_PORT="$EDGE_LOCAL_PORT" KUBE_CONTEXT="$TARGET_CONTEXT" bash "$ROOT_DIR/scripts/bootstrap-k8s-demo.sh"

  log "Suppression des anciens Jobs ponctuels (migrations et provisionnement idempotents)"
  kube -n "$NAMESPACE" delete job \
    pme-db-migrate \
    pme-keycloak-client-config \
    pme-keycloak-demo-users \
    pme-kafka-init \
    pme-postgres-exporter-init \
    --ignore-not-found

  log "Déploiement Kustomize dans le namespace $NAMESPACE"
  kube apply -k deploy/k8s/overlays/demo

  # Les images locales gardent des tags stables : forcer un nouveau PodTemplate
  # garantit que les Pods réutilisent bien les images fraîchement importées.
  # Tous les processus backend utilisent la même image API (API et workers).
  # Prometheus monte sa configuration avec subPath et doit aussi redémarrer.
  log "Redémarrage contrôlé de Keycloak, de l'API, du frontend, des workers et de Prometheus"
  for deployment in api frontend outbox-relay order-audit-consumer prometheus; do
    kube -n "$NAMESPACE" rollout restart "deployment/$deployment"
  done
  kube -n "$NAMESPACE" rollout restart statefulset/keycloak

  log "Attente de PostgreSQL, Keycloak et Kafka"
  kube -n "$NAMESPACE" rollout status statefulset/postgres --timeout=300s
  kube -n "$NAMESPACE" rollout status statefulset/keycloak --timeout=360s
  kube -n "$NAMESPACE" rollout status statefulset/kafka --timeout=360s

  log "Attente de l'initialisation du compte de métriques PostgreSQL"
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-postgres-exporter-init --timeout=600s

  log "Attente des migrations, de la configuration OIDC et des topics Kafka"
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-db-migrate --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-keycloak-client-config --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-keycloak-demo-users --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-kafka-init --timeout=600s

  log "Attente de l'API, des workers et de la supervision"
  for deployment in api frontend outbox-relay order-audit-consumer postgres-exporter prometheus grafana; do
    kube -n "$NAMESPACE" rollout status "deployment/$deployment" --timeout=360s
  done

  log "Création idempotente des données de démonstration"
  kube -n "$NAMESPACE" exec deployment/api -- python -m app.seed_demo

  local bind_notice
  bind_notice="127.0.0.1"
  if [[ -n "${CODESPACE_NAME-}" ]]; then
    bind_notice="0.0.0.0 (port-forward Codespaces)"
  fi
  log "Démarrage des port-forward sur $bind_notice"
  start_port_forward edge traefik "$EDGE_LOCAL_PORT" 80 kube-system
  start_port_forward keycloak keycloak 8081 8080
  start_port_forward api api 8000 8000
  start_port_forward grafana grafana 3000 3000
  start_port_forward prometheus prometheus 9090 9090

  log "Contrôles HTTP et vérification du catalogue"
  wait_http "http://127.0.0.1:8000/ready"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/runtime-config.js"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/healthz"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/realms/pme/.well-known/openid-configuration"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html"
  wait_http "http://127.0.0.1:3000/api/health"
  wait_http "http://127.0.0.1:9090/-/ready"

  log "Vérification de l'entrée Traefik, des en-têtes et des refus d'accès"
  public_oidc_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}')"
  public_frontend_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls -o jsonpath='{.data.FRONTEND_PUBLIC_URL}')"
  verify_frontend_static_assets "$public_oidc_url" "$public_frontend_url"
  edge_discovery="$(curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/realms/pme/.well-known/openid-configuration")"
  printf '%s' "$edge_discovery" | python3 -c 'import json,sys; d=json.load(sys.stdin); expected=sys.argv[1]+"/realms/pme"; assert d.get("issuer")==expected, f"Issuer OIDC inattendu : {d.get(chr(105)+chr(115)+chr(115)+chr(117)+chr(101)+chr(114))!r}, attendu {expected!r}"; print("Issuer OIDC public confirmé derrière Traefik.")' "$public_oidc_url"
  edge_headers="$(curl --silent --show-error --head "http://127.0.0.1:${EDGE_LOCAL_PORT}/")"
  silent_sso_headers="$(curl --silent --show-error --head "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html")"
  printf '%s' "$silent_sso_headers" | grep -iq '^X-Frame-Options: SAMEORIGIN' || die "Le callback OIDC silencieux doit autoriser uniquement l'intégration same-origin."
  printf '%s' "$silent_sso_headers" | grep -iq '^X-Content-Type-Options: nosniff' || die "L'en-tête nosniff est absent du callback OIDC silencieux."
  printf '%s' "$silent_sso_headers" | grep -Fiq "Content-Security-Policy: default-src 'none'; script-src 'unsafe-inline'; frame-ancestors 'self'; base-uri 'none'" || die "La CSP restrictive du callback OIDC silencieux est absente."
  curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html" | grep -Fq 'parent.postMessage(location.href, location.origin)' || die "Le callback OIDC silencieux servi par le frontend est incomplet."
  for header in "Strict-Transport-Security:" "X-Content-Type-Options: nosniff" "X-Frame-Options: DENY" "Referrer-Policy: strict-origin-when-cross-origin"; do
    printf '%s' "$edge_headers" | grep -iq "$header" || die "En-tête de sécurité absent de la réponse Traefik : $header"
  done
  api_denial="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/auth/me" || true)"
  [[ "$api_denial" == "401" ]] || die "La route API via Traefik devait refuser l'accès anonyme avec HTTP 401, reçu $api_denial."
  admin_denial="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/admin/products?limit=100" || true)"
  [[ "$admin_denial" == "401" ]] || die "La route administrative API devait refuser l'accès anonyme avec HTTP 401, reçu $admin_denial."
  admin_console_code="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/admin/realms/master" || true)"
  [[ "$admin_console_code" == "404" ]] || die "Le chemin Keycloak /admin doit rester non routé par Traefik (HTTP 404 attendu, reçu $admin_console_code)."
  log "Traefik : OIDC public, API protégée (401), console Keycloak non routée et en-têtes de sécurité confirmés."

  log "Vérification des cibles Prometheus, de PostgreSQL et des alertes"
  local targets_json query_json rules_json
  local prometheus_ready="false"
  for attempt in {1..30}; do
    targets_json="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/targets?state=active" 2>/dev/null || true)"
    if [[ -n "$targets_json" ]] && printf '%s' "$targets_json" | python3 -c '
import json, sys
data = json.load(sys.stdin)["data"]["activeTargets"]
expected = {"fastapi", "postgres", "keycloak", "kafka-order-audit-consumer"}
states = {target["labels"].get("job"): target["health"] for target in data}
missing = expected - set(states)
down = {name: states.get(name) for name in expected if states.get(name) != "up"}
if missing or down:
    raise SystemExit(f"Cibles manquantes={sorted(missing)}, indisponibles={down}")
' >/dev/null 2>&1; then
      query_json="$(curl --fail --silent --show-error --get --data-urlencode 'query=pg_up' "http://127.0.0.1:9090/api/v1/query" 2>/dev/null || true)"
      if [[ -n "$query_json" ]] && printf '%s' "$query_json" | python3 -c '
import json, sys
results = json.load(sys.stdin).get("data", {}).get("result", [])
values = [
    float(item["value"][1])
    for item in results
    if isinstance(item.get("value"), list) and len(item["value"]) == 2
]
if not any(value == 1.0 for value in values):
    raise SystemExit("La métrique pg_up ne confirme pas une connexion PostgreSQL valide.")
' >/dev/null 2>&1; then
        rules_json="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/rules?type=alert" 2>/dev/null || true)"
        if [[ -n "$rules_json" ]] && printf '%s' "$rules_json" | python3 -c '
import json, sys
groups = json.load(sys.stdin).get("data", {}).get("groups", [])
names = {rule.get("name") for group in groups for rule in group.get("rules", [])}
required = {"PmeScrapeTargetDown", "PmePostgresUnavailable", "PmeKafkaOrderConsumerDeadLettered"}
missing = required - names
if missing:
    raise SystemExit(f"Règles Prometheus absentes : {sorted(missing)}")
' >/dev/null 2>&1; then
          prometheus_ready="true"
          break
        fi
      fi
    fi
    sleep 2
  done
  [[ "$prometheus_ready" == "true" ]] || die "Prometheus n'a pas rendu UP les quatre cibles, confirmé pg_up=1 et chargé les alertes dans les 60 secondes."
  log "Prometheus : 4 cibles métier UP, PostgreSQL joignable et règles d'alerte chargées."

  local keycloak_code
  keycloak_code="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:8081/realms/pme/.well-known/openid-configuration" || true)"
  case "$keycloak_code" in
    200|301|302|303|307|308) log "Endpoint OIDC Keycloak joignable (HTTP $keycloak_code)" ;;
    *) die "Endpoint OIDC Keycloak non disponible (HTTP $keycloak_code)." ;;
  esac

  verify_catalogue_and_stock
  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    seed_observability_metrics
  log "Vérification finale de la topologie, du quorum etcd et du placement des workloads"
    validate_lab_topology --namespace "$NAMESPACE"
  fi
  kube -n "$NAMESPACE" get pods -o wide
  print_urls
}

case "$ACTION" in
  status)
    run_status
    ;;
  stop)
    run_stop
    ;;
  up)
    trap 'rc=$?; if [[ "$rc" -ne 0 ]]; then echo; echo "Le déploiement a échoué. Diagnostic Kubernetes :" >&2; show_diagnostics >&2; fi' EXIT
    run_up
    trap - EXIT
    ;;
esac
\n'/, }. ${query_error:+Dernière erreur kubectl : $query_error} Aucune ressource ni aucun volume n'a été supprimé. Si le cluster est un ancien cluster mono-serveur SQLite, il ne peut pas être converti en etcd HA ; vérifier et sauvegarder ses données avant toute décision de recréation."
}

label_local_cluster_nodes() {
  local index zone node
  for ((index = 0; index < K3D_SERVERS; index++)); do
    node="k3d-${CLUSTER_NAME}-server-${index}"
    zone="lab-zone-$((index + 1))"
    kube label node "$node" \
      pme.io/role=control-plane \
      topology.kubernetes.io/zone="$zone" --overwrite
  done

  for ((index = 0; index < K3D_AGENTS; index++)); do
    node="k3d-${CLUSTER_NAME}-agent-${index}"
    zone="lab-zone-$((index % 3 + 1))"
    kube label node "$node" \
      pme.io/role=worker \
      topology.kubernetes.io/zone="$zone" --overwrite
  done
}

validate_lab_topology() {
  PATH="$TOOL_BIN:$PATH" python3 "$ROOT_DIR/scripts/check_k3d_lab_topology.py" \
    --context "$TARGET_CONTEXT" \
    --expected-servers "$K3D_SERVERS" \
    --expected-agents "$K3D_AGENTS" "$@"
}

verify_custom_worker_nodes() {
  local workers
  workers="$(kube get nodes -l pme.io/role=worker -o name)"
  [[ -n "$workers" ]] || die "Le contexte local personnalisé doit avoir au moins un nœud portant pme.io/role=worker avant d'utiliser l'overlay de démonstration."
}

cluster_exists() {
  "$K3D_BIN" cluster list 2>/dev/null | awk -v cluster="$CLUSTER_NAME" '$1 == cluster { found=1 } END { exit !found }'
}

ensure_cluster() {
  ensure_k3d
  command -v docker >/dev/null 2>&1 || die "Docker CLI introuvable dans ce Codespace."
  docker info >/dev/null 2>&1 || die "Le moteur Docker n'est pas disponible. Vérifie que le Codespace a bien son moteur Docker."

  if cluster_exists; then
    log "Réutilisation du cluster K3d unique $CLUSTER_NAME"
    "$K3D_BIN" cluster start "$CLUSTER_NAME"
  else
    log "Création du cluster K3d $CLUSTER_NAME : $K3D_SERVERS serveurs etcd + $K3D_AGENTS agents"
    "$K3D_BIN" cluster create "$CLUSTER_NAME" \
      --image "$K3S_IMAGE" \
      --servers "$K3D_SERVERS" \
      --agents "$K3D_AGENTS" \
      --subnet auto \
      --wait --timeout 600s \
      --kubeconfig-update-default --kubeconfig-switch-context=false
  fi

  "$K3D_BIN" kubeconfig merge "$CLUSTER_NAME" --kubeconfig-merge-default --kubeconfig-switch-context=false >/dev/null
  kube config get-contexts -o name | grep -Fxq "$TARGET_CONTEXT" || die "Le contexte $TARGET_CONTEXT n'a pas été créé dans kubeconfig."

  verify_local_cluster_shape
  label_local_cluster_nodes
  validate_lab_topology
}

check_selected_context() {
  if [[ "$CUSTOM_CONTEXT" == "true" ]]; then
    ensure_kubectl
    kube config get-contexts -o name | grep -Fxq "$TARGET_CONTEXT" || die "Le contexte local $TARGET_CONTEXT n'existe pas dans kubeconfig."
  fi
}

stop_one_forward() {
  local name="$1" pid_file pid command_line
  pid_file="$PID_DIR/$name.pid"
  [[ -f "$pid_file" ]] || return 0
  pid="$(cat "$pid_file" 2>/dev/null || true)"

  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    command_line="$(ps -p "$pid" -o args= 2>/dev/null || true)"
    if [[ "$command_line" == *"port-forward"* ]]; then
      kill "$pid" 2>/dev/null || true
      for _ in {1..5}; do
        kill -0 "$pid" 2>/dev/null || break
        sleep 1
      done
      kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
    fi
  fi
  rm -f "$pid_file"
}

stop_forwards() {
  for name in edge frontend keycloak api grafana prometheus; do
    stop_one_forward "$name"
  done
}

show_diagnostics() {
  echo
  echo "État des nœuds :"
  kube get nodes -o wide 2>/dev/null || true

  echo
  echo "URL OIDC publique configurée (aucun secret affiché) :"
  kube -n "$NAMESPACE" get configmap pme-public-urls \
    -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}' 2>/dev/null || true
  echo

  echo
  echo "État des Pods et des Jobs dans $NAMESPACE :"
  kube -n "$NAMESPACE" get pods -o wide 2>/dev/null || true
  kube -n "$NAMESPACE" get jobs 2>/dev/null || true

  echo
  echo "Derniers événements Kubernetes :"
  kube -n "$NAMESPACE" get events --sort-by=.lastTimestamp 2>/dev/null | tail -n 30 || true

  echo
  echo "Journaux ciblés (frontend, Keycloak, API, Prometheus, Traefik) :"
  kube -n "$NAMESPACE" logs deployment/frontend --all-containers=true --tail=80 2>/dev/null || true
  kube -n "$NAMESPACE" logs statefulset/keycloak --all-containers=true --tail=40 2>/dev/null || true
  kube -n "$NAMESPACE" logs deployment/api --all-containers=true --tail=40 2>/dev/null || true
  kube -n "$NAMESPACE" logs deployment/prometheus --all-containers=true --tail=40 2>/dev/null || true
  kube -n kube-system logs deployment/traefik --all-containers=true --tail=40 2>/dev/null || true

  echo
  echo "Journaux des port-forward locaux :"
  local forward_log
  for forward_log in edge keycloak api prometheus grafana; do
    if [[ -f "$LOG_DIR/$forward_log.log" ]]; then
      echo "--- $forward_log ---"
      tail -n 20 "$LOG_DIR/$forward_log.log" 2>/dev/null || true
    fi
  done

  if [[ "$TARGET_CONTEXT" == "$DEFAULT_CONTEXT" ]] && command -v docker >/dev/null 2>&1; then
    echo
    echo "Vérification containerd sur les nœuds K3d :"
    local node
    while IFS= read -r node; do
      if docker exec "$node" /bin/ctr \
        --address /run/k3s/containerd/containerd.sock version 2>&1; then
        echo "containerd OK : $node"
      else
        echo "containerd indisponible : $node"
      fi
    done < <(k3d_expected_nodes)
  fi
}

start_port_forward() {
  local name="$1" service="$2" local_port="$3" target_port="$4" namespace="${5:-$NAMESPACE}" pid_file log_file bind_address pid command_line
  pid_file="$PID_DIR/$name.pid"
  log_file="$LOG_DIR/$name.log"

  stop_one_forward "$name"

  if python3 - "$local_port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
  then
    die "Le port local $local_port est déjà utilisé. Arrête le service qui l'occupe, puis relance le script."
  fi

  bind_address="127.0.0.1"
  if [[ -n "${CODESPACE_NAME-}" ]]; then
    bind_address="0.0.0.0"
  fi

  log "Ouverture du port-forward $service : $local_port -> $target_port"
  nohup "$KUBECTL_BIN" --context "$TARGET_CONTEXT" -n "$namespace" port-forward --address "$bind_address" "svc/$service" "$local_port:$target_port" > "$log_file" 2>&1 < /dev/null &
  pid="$!"
  printf '%s\n' "$pid" > "$pid_file"

  for _ in {1..20}; do
    if ! kill -0 "$pid" 2>/dev/null; then
      cat "$log_file" >&2 || true
      die "Le port-forward $service s'est arrêté prématurément."
    fi
    if python3 - "$local_port" <<'PY'
import socket
import sys
with socket.socket() as sock:
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
    then
      return 0
    fi
    sleep 1
  done

  cat "$log_file" >&2 || true
  die "Le port $local_port n'est pas devenu disponible pour $service."
}

wait_for_traefik_addon() {
  local attempt found="false"
  log "Attente de l'installation de l'add-on Traefik par K3s (maximum 5 minutes)"
  for attempt in {1..100}; do
    if kube -n kube-system get deployment traefik >/dev/null 2>&1; then
      found="true"
      break
    fi
    sleep 3
  done

  [[ "$found" == "true" ]] || {
    kube -n kube-system get pods -o wide >&2 || true
    die "Le Deployment Traefik fourni par K3s n'est pas apparu dans kube-system après 5 minutes."
  }

  kube -n kube-system rollout status deployment/traefik --timeout=300s
  kube wait --for=condition=Established crd/middlewares.traefik.io --timeout=120s
  log "Traefik est prêt et ses CRD Middleware sont établies."
}

wait_http() {
  local url="$1"
  for _ in {1..40}; do
    if curl --connect-timeout 3 --max-time 8 --fail --silent "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  die "Le service ne répond pas sur $url."
}

k3d_expected_nodes() {
  local index
  for ((index = 0; index < K3D_SERVERS; index++)); do
    printf 'k3d-%s-server-%s\n' "$CLUSTER_NAME" "$index"
  done
  for ((index = 0; index < K3D_AGENTS; index++)); do
    printf 'k3d-%s-agent-%s\n' "$CLUSTER_NAME" "$index"
  done
}

wait_for_k3d_containerd() {
  local attempt node all_ready
  log "Vérification de containerd sur les $((K3D_SERVERS + K3D_AGENTS)) nœuds K3d"
  for attempt in {1..30}; do
    all_ready="true"
    while IFS= read -r node; do
      if ! docker exec "$node" /bin/ctr \
        --address /run/k3s/containerd/containerd.sock version >/dev/null 2>&1; then
        all_ready="false"
        break
      fi
    done < <(k3d_expected_nodes)

    if [[ "$all_ready" == "true" ]]; then
      log "Containerd répond sur tous les nœuds K3d."
      return 0
    fi
    sleep 2
  done

  echo "ERREUR : containerd ne répond pas sur tous les nœuds après 60 secondes." >&2
  while IFS= read -r node; do
    if docker inspect "$node" >/dev/null 2>&1; then
      docker exec "$node" sh -c 'ps | grep "[c]ontainerd" || true' >&2 || true
    else
      echo "Nœud Docker absent : $node" >&2
    fi
  done < <(k3d_expected_nodes)
  return 1
}

verify_k3d_images_on_all_nodes() {
  local node images image
  while IFS= read -r node; do
    images="$(docker exec "$node" /bin/ctr \
      --address /run/k3s/containerd/containerd.sock \
      --namespace k8s.io images ls 2>&1)" || {
      echo "ERREUR : impossible de lire les images sur $node : $images" >&2
      return 1
    }

    for image in "$API_IMAGE" "$FRONTEND_IMAGE"; do
      if ! grep -Fq "$image" <<< "$images"; then
        echo "ERREUR : image absente sur $node : $image" >&2
        return 1
      fi
    done
    echo "Images API et frontend présentes sur $node."
  done < <(k3d_expected_nodes)
}

import_k3d_images_with_retry() {
  local attempt
  for attempt in 1 2 3; do
    log "Import des images dans K3d (tentative $attempt/3)"
    if "$K3D_BIN" image import --cluster "$CLUSTER_NAME" "$API_IMAGE" "$FRONTEND_IMAGE"; then
      if verify_k3d_images_on_all_nodes; then
        log "Les deux images sont vérifiées sur tous les nœuds K3d."
        return 0
      fi
    else
      echo "L'import K3d a échoué à la tentative $attempt/3." >&2
    fi

    if [[ "$attempt" -lt 3 ]]; then
      log "Attente du runtime containerd avant une nouvelle tentative d'import"
      wait_for_k3d_containerd || true
      sleep "$((attempt * 3))"
    fi
  done

  echo "ERREUR : les images API/frontend n'ont pas pu être importées et vérifiées sur les $((K3D_SERVERS + K3D_AGENTS)) nœuds." >&2
  return 1
}

build_local_application_images() {
  command -v docker >/dev/null 2>&1 || die "Docker est requis pour construire les images locales du projet."
  # Le laboratoire doit tester les images du commit courant, jamais une image distante potentiellement obsolète.
  log "Construction des images API et frontend depuis la branche courante"
  docker build --tag "$API_IMAGE" --file backend/Dockerfile backend
  log "Compilation du frontend statique pour K3d (Vite n'est pas exposé en mode développement)"
  docker build --tag "$FRONTEND_IMAGE" --file frontend/Dockerfile.k8s frontend

  case "$TARGET_CONTEXT" in
    k3d-*)
      [[ -x "$K3D_BIN" ]] || die "Le binaire k3d local est introuvable pour importer les images."
      if [[ "${TARGET_CONTEXT#k3d-}" == "$CLUSTER_NAME" ]]; then
        wait_for_k3d_containerd || die "Containerd n'est pas prêt sur tous les nœuds K3d."
        import_k3d_images_with_retry || die "Échec de l'import vérifié des images K3d."
      else
        "$K3D_BIN" image import --cluster "${TARGET_CONTEXT#k3d-}" "$API_IMAGE" "$FRONTEND_IMAGE"
      fi
      ;;
    kind-*)
      command -v kind >/dev/null 2>&1 || die "kind est requis pour importer les images dans $TARGET_CONTEXT."
      kind load docker-image "$API_IMAGE" "$FRONTEND_IMAGE" --name "${TARGET_CONTEXT#kind-}"
      ;;
    minikube)
      command -v minikube >/dev/null 2>&1 || die "minikube est requis pour importer les images."
      minikube image load "$API_IMAGE"
      minikube image load "$FRONTEND_IMAGE"
      ;;
    *)
      die "Import d'images locales non pris en charge pour le contexte $TARGET_CONTEXT."
      ;;
  esac
  log "Images locales importées : API et frontend issus du code de cette branche."
}

verify_catalogue_and_stock() {
  local products stores paris_id product_id availability
  products="$(curl --fail --silent --show-error "http://127.0.0.1:8000/products")"
  stores="$(curl --fail --silent --show-error "http://127.0.0.1:8000/stores")"

  printf '%s' "$products" | python3 -c 'import json,sys; p=json.load(sys.stdin); expected={f"PME-DEMO-{i:03d}" for i in range(1,7)}; actual={x.get("sku") for x in p}; assert len(p)==6 and actual==expected, f"Catalogue inattendu : {p!r}"; print("Catalogue API : six ouvrages vérifiés.")'
  printf '%s' "$stores" | python3 -c 'import json,sys; s=json.load(sys.stdin); assert len(s)==2 and any(x.get("code")=="DEMO-PARIS" for x in s), f"Magasins inattendus : {s!r}"; print("Magasins : Paris et Lyon vérifiés.")'

  paris_id="$(printf '%s' "$stores" | python3 -c 'import json,sys; print(next(x["id"] for x in json.load(sys.stdin) if x["code"]=="DEMO-PARIS"))')"
  product_id="$(printf '%s' "$products" | python3 -c 'import json,sys; print(next(x["id"] for x in json.load(sys.stdin) if x["sku"]=="PME-DEMO-001"))')"
  availability="$(curl --fail --silent --show-error "http://127.0.0.1:8000/stores/$paris_id/products/$product_id/availability")"
  printf '%s' "$availability" | python3 -c 'import json,sys; a=json.load(sys.stdin); q=a.get("quantity"); assert isinstance(q,int) and q>=0 and a.get("available") is (q>0), f"Disponibilité incohérente : {a!r}"; print("Disponibilité vérifiée (stock Paris : %s, disponible=%s)." % (q, a.get("available")))'

  curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/products" | python3 -c 'import json,sys; p=json.load(sys.stdin); expected={f"PME-DEMO-{i:03d}" for i in range(1,7)}; actual={x.get("sku") for x in p}; assert len(p)==6 and actual==expected, f"Proxy frontend inattendu : {p!r}"; print("Proxy frontend : six produits vérifiés.")'
}

verify_frontend_static_assets() {
  local expected_keycloak_url="$1"
  local expected_frontend_url="$2"
  log "Vérification des fichiers React compilés servis à travers Traefik"
  python3 - "$EDGE_LOCAL_PORT" "$expected_keycloak_url" "$expected_frontend_url" <<'PY'
from html.parser import HTMLParser
from urllib.request import urlopen
import sys

port, expected_keycloak, expected_frontend = sys.argv[1:]
base = f"http://127.0.0.1:{port}"

class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.javascript = []
        self.stylesheets = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "script" and attrs.get("src"):
            self.javascript.append(attrs["src"])
        if tag == "link" and "stylesheet" in attrs.get("rel", "").split():
            if attrs.get("href"):
                self.stylesheets.append(attrs["href"])

with urlopen(base + "/", timeout=10) as response:
    html = response.read().decode("utf-8")
    assert response.status == 200
    assert 'id="root"' in html, "Le point de montage React est absent."
    assert "/src/main.jsx" not in html, "Le frontend servi est encore le serveur Vite de développement."
    assert "/@vite/client" not in html and "/@fs/" not in html, "Un chemin interne Vite est encore publié."

parser = Assets()
parser.feed(html)
javascript = [item for item in parser.javascript if item.startswith("/assets/") and item.endswith(".js")]
stylesheets = [item for item in parser.stylesheets if item.startswith("/assets/") and item.endswith(".css")]
assert javascript, f"Aucun bundle JavaScript compilé trouvé dans index.html : {parser.javascript!r}"

for asset in javascript + stylesheets:
    with urlopen(base + asset, timeout=10) as response:
        payload = response.read()
        content_type = response.headers.get("Content-Type", "").lower()
        assert response.status == 200 and payload, f"Asset vide ou inaccessible : {asset}"
        if asset.endswith(".js"):
            assert "javascript" in content_type, f"Mauvais Content-Type pour {asset}: {content_type}"
            assert b"/@fs/" not in payload, f"Bundle de développement Vite détecté dans {asset}"
        else:
            assert "text/css" in content_type, f"Mauvais Content-Type pour {asset}: {content_type}"

with urlopen(base + "/runtime-config.js", timeout=10) as response:
    runtime_config = response.read().decode("utf-8")
    assert response.status == 200
    assert expected_keycloak in runtime_config, "URL Keycloak runtime différente du ConfigMap."
    assert expected_frontend in runtime_config, "Origine frontend runtime différente du ConfigMap."
    assert '"/api"' in runtime_config, "Base URL de l'API runtime absente."

with urlopen(base + "/healthz", timeout=10) as response:
    assert response.status == 200 and response.read().strip() == b"ok"

print(f"Frontend statique vérifié : {len(javascript)} bundle(s) JS, {len(stylesheets)} feuille(s) CSS, runtime OIDC/API cohérent.")
PY
}

seed_observability_metrics() {
  log "Génération d'un trafic de lecture contrôlé pour les graphiques API"
  for request in {1..30}; do
    curl --fail --silent --show-error "http://127.0.0.1:8000/products" >/dev/null
    curl --fail --silent --show-error "http://127.0.0.1:8000/stores" >/dev/null
  done

  log "Publication de cinq événements de commande via la Transactional Outbox"
  local event_id
  for event in {1..5}; do
    event_id="$(kube -n "$NAMESPACE" exec deployment/api -- python -m app.ops.kafka_outbox_smoke seed | tail -n 1)"
    [[ "$event_id" =~ ^[0-9a-fA-F-]{36}$ ]] || die "L'outil Outbox n'a pas retourné un identifiant d'événement valide."
    kube -n "$NAMESPACE" exec deployment/api -- python -m app.ops.kafka_outbox_smoke verify "$event_id"
  done

  log "Vérification de la découverte de chaque Pod API et consommateur Kafka"
  local targets_response discovery_ready="false"
  for attempt in {1..30}; do
    targets_response="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/targets?state=active" 2>/dev/null || true)"
    if printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
expected = {
    "fastapi": "API",
    "kafka-order-audit-consumer": "consommateur Kafka",
}
for job, label in expected.items():
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    if len(addresses) < 2:
        raise SystemExit(
            f"Prometheus doit scrapper chaque Pod {label} : "
            f"{len(addresses)} cible(s) UP trouvée(s)."
        )
    print(f"Prometheus scrappe {len(addresses)} Pods {label} séparément.")
' >/dev/null 2>&1; then
      discovery_ready="true"
      break
    fi
    sleep 2
  done
  [[ "$discovery_ready" == "true" ]] || {
    printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
for job, label in (("fastapi", "API"), ("kafka-order-audit-consumer", "consommateur Kafka")):
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    print(f"{label} : {len(addresses)} cible(s) Prometheus UP.")
' 2>/dev/null || true
    die "Prometheus n'a pas découvert séparément les deux réplicas API et les deux consommateurs Kafka après 60 secondes."
  }
  printf '%s' "$targets_response" | python3 -c '
import json, sys
targets = json.load(sys.stdin).get("data", {}).get("activeTargets", [])
for job, label in (("fastapi", "API"), ("kafka-order-audit-consumer", "consommateur Kafka")):
    selected = [
        target for target in targets
        if target.get("labels", {}).get("job") == job and target.get("health") == "up"
    ]
    addresses = {target.get("scrapeUrl") for target in selected}
    print(f"Prometheus scrappe {len(addresses)} Pods {label} séparément.")
'

  log "Attente du scrape Prometheus des cinq événements Kafka"
  local observed="false"
  local metrics_response
  for attempt in {1..30}; do
    metrics_response="$(curl --fail --silent --show-error --get --data-urlencode 'query=sum(pme_order_events_processed_total{job="kafka-order-audit-consumer"})' "http://127.0.0.1:9090/api/v1/query" 2>/dev/null || true)"
    if printf '%s' "$metrics_response" | python3 -c '
import json, sys
rows = json.load(sys.stdin).get("data", {}).get("result", [])
value = sum((float(row["value"][1]) for row in rows), 0.0)
if value < 5:
    raise SystemExit(1)
' >/dev/null 2>&1; then
      observed="true"
      break
    fi
    sleep 2
  done
  [[ "$observed" == "true" ]] || die "Prometheus n'a pas observé les cinq événements traités par Kafka sur l'ensemble des Pods."

  if [[ -n "${CODESPACE_NAME-}" ]]; then
    command -v uv >/dev/null 2>&1 || die "uv est requis dans Codespaces pour exécuter le scénario de refus Keycloak et vérifier Grafana."
    local keycloak_password grafana_password keycloak_public_url
    keycloak_password="$(python3 - "$ROOT_DIR/.local/k8s-demo-secrets.env" KEYCLOAK_ADMIN_PASSWORD <<'PY'
import sys
from pathlib import Path
values = dict(line.split("=", 1) for line in Path(sys.argv[1]).read_text().splitlines() if "=" in line)
print(values.get(sys.argv[2], ""))
PY
)"
    grafana_password="$(python3 - "$ROOT_DIR/.local/k8s-demo-secrets.env" GRAFANA_ADMIN_PASSWORD <<'PY'
import sys
from pathlib import Path
values = dict(line.split("=", 1) for line in Path(sys.argv[1]).read_text().splitlines() if "=" in line)
print(values.get(sys.argv[2], ""))
PY
)"
    [[ -n "$keycloak_password" && -n "$grafana_password" ]] || die "Les secrets Keycloak/Grafana sont absents du fichier local."

    # L'émetteur OIDC doit être l'URL publique réellement publiée par le ConfigMap :
    # HTTPS via le domaine de transfert Codespaces, HTTP localhost en exécution locale.
    # Les opérations d'administration restent sur le port-forward interne.
    keycloak_public_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}')"
    public_frontend_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.FRONTEND_PUBLIC_URL}')"
    public_api_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls \
      -o jsonpath='{.data.API_PUBLIC_URL}')"
    case "$keycloak_public_url" in
      http://*|https://*) ;;
      *) die "URL OIDC publique absente ou invalide dans le ConfigMap pme-public-urls." ;;
    esac

    log "URL OIDC publique détectée pour la sonde : $keycloak_public_url"
    log "Simulation d'une authentification refusée et d'un accès API anonyme"
    KEYCLOAK_ADMIN_PASSWORD="$keycloak_password" \
      PME_EDGE_PORT="$EDGE_LOCAL_PORT" \
      FRONTEND_PUBLIC_URL="$public_frontend_url" \
      API_PUBLIC_URL="$public_api_url" \
      KEYCLOAK_PUBLIC_URL="$keycloak_public_url" \
      KEYCLOAK_INTERNAL_URL="http://127.0.0.1:8081" \
      API_BASE_URL="http://127.0.0.1:8000" \
      PROMETHEUS_URL="http://127.0.0.1:9090" \
      PYTHONPATH="$ROOT_DIR/backend${PYTHONPATH:+:$PYTHONPATH}" \
      uv run --project backend --locked --extra dev python scripts/simulate_keycloak_failed_login.py

    log "Validation des dashboards et requêtes PromQL depuis Grafana"
    GRAFANA_ADMIN_PASSWORD="$grafana_password" \
      GRAFANA_URL="http://127.0.0.1:3000" \
      PROMETHEUS_URL="http://127.0.0.1:9090" \
      uv run --project backend --locked --extra dev python scripts/check_observability_stack.py
  else
    log "Trafic API et événements Kafka préchargés ; la simulation Keycloak/Grafana complète s'exécute dans le Codespace."
  fi
}

print_urls() {
  local frontend keycloak api grafana prometheus
  if [[ -n "${CODESPACE_NAME-}" && -n "${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN-}" ]]; then
    local domain="$GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"
    frontend="https://$CODESPACE_NAME-${EDGE_LOCAL_PORT}.$domain"
    keycloak="https://$CODESPACE_NAME-8081.$domain"
    api="https://$CODESPACE_NAME-8000.$domain"
    grafana="https://$CODESPACE_NAME-3000.$domain"
    prometheus="https://$CODESPACE_NAME-9090.$domain"
  else
    frontend="http://localhost:${EDGE_LOCAL_PORT}"
    keycloak="http://localhost:8081"
    api="http://localhost:8000"
    grafana="http://localhost:3000"
    prometheus="http://localhost:9090"
  fi

  printf '\n=== La Petite Maison de l’Épouvante — laboratoire Kubernetes ===\n'
  printf 'Boutique / entrée Traefik : %s\n' "$frontend"
  printf 'OIDC public (realm pme)   : %s/realms/pme\n' "$frontend"
  printf 'Console Keycloak (privée) : %s/admin/\n' "$keycloak"
  printf 'API publique              : %s/api\n' "$frontend"
  printf 'API directe (privée)      : %s/health\n' "$api"
  printf 'Grafana     : %s (compte admin)\n' "$grafana"
  printf 'Prometheus  : %s\n' "$prometheus"
  printf 'Secrets     : %s/.local/k8s-demo-secrets.env\n' "$ROOT_DIR"
  printf 'Compte client : client-demo (rôle customer)\n'
  printf 'Compte admin métier : admin-demo (rôles customer, admin)\n'
  printf '%s\n' "Comptes métier : grep -E '^(PME_CUSTOMER_PASSWORD|PME_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env"
  printf '%s\n' "Admin Keycloak/Grafana : grep -E '^(KEYCLOAK_ADMIN_PASSWORD|GRAFANA_ADMIN_PASSWORD)=' .local/k8s-demo-secrets.env"
  printf 'Logs        : %s\n' "$LOG_DIR"
  printf '\nLes ports Codespaces restent privés par défaut.\n'
  printf 'Pour arrêter les accès et mettre le cluster en pause : bash scripts/k8s-demo.sh stop\n'
}

run_status() {
  ensure_kubectl
  check_selected_context
  log "Contexte Kubernetes : $TARGET_CONTEXT"
  kube get nodes -o wide -L pme.io/role -L topology.kubernetes.io/zone
  kube -n "$NAMESPACE" get pods -o wide
  kube -n "$NAMESPACE" get jobs
}

run_stop() {
  log "Arrêt des port-forward locaux"
  stop_forwards

  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    if [[ -x "$K3D_BIN" ]] && cluster_exists; then
      "$K3D_BIN" cluster stop "$CLUSTER_NAME"
      log "Cluster k3d arrêté. Les données du cluster ne sont pas supprimées."
    else
      log "Aucun cluster k3d $CLUSTER_NAME à arrêter."
    fi
  else
    log "Cluster $TARGET_CONTEXT laissé intact (contexte externe au cluster k3d PME)."
  fi
}

run_up() {
  ensure_kubectl
  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    ensure_cluster
  else
    check_selected_context
    verify_custom_worker_nodes
    log "Réutilisation du cluster local existant : $TARGET_CONTEXT"
  fi

  kube get nodes --request-timeout=30s >/dev/null || die "Le cluster $TARGET_CONTEXT ne répond pas."
  wait_for_traefik_addon
  build_local_application_images
  PATH="$TOOL_BIN:$PATH" PME_EDGE_PORT="$EDGE_LOCAL_PORT" KUBE_CONTEXT="$TARGET_CONTEXT" bash "$ROOT_DIR/scripts/bootstrap-k8s-demo.sh"

  log "Suppression des anciens Jobs ponctuels (migrations et provisionnement idempotents)"
  kube -n "$NAMESPACE" delete job \
    pme-db-migrate \
    pme-keycloak-client-config \
    pme-keycloak-demo-users \
    pme-kafka-init \
    pme-postgres-exporter-init \
    --ignore-not-found

  log "Déploiement Kustomize dans le namespace $NAMESPACE"
  kube apply -k deploy/k8s/overlays/demo

  # Les images locales gardent des tags stables : forcer un nouveau PodTemplate
  # garantit que les Pods réutilisent bien les images fraîchement importées.
  # Tous les processus backend utilisent la même image API (API et workers).
  # Prometheus monte sa configuration avec subPath et doit aussi redémarrer.
  log "Redémarrage contrôlé de Keycloak, de l'API, du frontend, des workers et de Prometheus"
  for deployment in api frontend outbox-relay order-audit-consumer prometheus; do
    kube -n "$NAMESPACE" rollout restart "deployment/$deployment"
  done
  kube -n "$NAMESPACE" rollout restart statefulset/keycloak

  log "Attente de PostgreSQL, Keycloak et Kafka"
  kube -n "$NAMESPACE" rollout status statefulset/postgres --timeout=300s
  kube -n "$NAMESPACE" rollout status statefulset/keycloak --timeout=360s
  kube -n "$NAMESPACE" rollout status statefulset/kafka --timeout=360s

  log "Attente de l'initialisation du compte de métriques PostgreSQL"
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-postgres-exporter-init --timeout=600s

  log "Attente des migrations, de la configuration OIDC et des topics Kafka"
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-db-migrate --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-keycloak-client-config --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-keycloak-demo-users --timeout=600s
  kube -n "$NAMESPACE" wait --for=condition=complete job/pme-kafka-init --timeout=600s

  log "Attente de l'API, des workers et de la supervision"
  for deployment in api frontend outbox-relay order-audit-consumer postgres-exporter prometheus grafana; do
    kube -n "$NAMESPACE" rollout status "deployment/$deployment" --timeout=360s
  done

  log "Création idempotente des données de démonstration"
  kube -n "$NAMESPACE" exec deployment/api -- python -m app.seed_demo

  local bind_notice
  bind_notice="127.0.0.1"
  if [[ -n "${CODESPACE_NAME-}" ]]; then
    bind_notice="0.0.0.0 (port-forward Codespaces)"
  fi
  log "Démarrage des port-forward sur $bind_notice"
  start_port_forward edge traefik "$EDGE_LOCAL_PORT" 80 kube-system
  start_port_forward keycloak keycloak 8081 8080
  start_port_forward api api 8000 8000
  start_port_forward grafana grafana 3000 3000
  start_port_forward prometheus prometheus 9090 9090

  log "Contrôles HTTP et vérification du catalogue"
  wait_http "http://127.0.0.1:8000/ready"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/runtime-config.js"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/healthz"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/realms/pme/.well-known/openid-configuration"
  wait_http "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html"
  wait_http "http://127.0.0.1:3000/api/health"
  wait_http "http://127.0.0.1:9090/-/ready"

  log "Vérification de l'entrée Traefik, des en-têtes et des refus d'accès"
  public_oidc_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls -o jsonpath='{.data.KEYCLOAK_PUBLIC_URL}')"
  public_frontend_url="$(kube -n "$NAMESPACE" get configmap pme-public-urls -o jsonpath='{.data.FRONTEND_PUBLIC_URL}')"
  verify_frontend_static_assets "$public_oidc_url" "$public_frontend_url"
  edge_discovery="$(curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/realms/pme/.well-known/openid-configuration")"
  printf '%s' "$edge_discovery" | python3 -c 'import json,sys; d=json.load(sys.stdin); expected=sys.argv[1]+"/realms/pme"; assert d.get("issuer")==expected, f"Issuer OIDC inattendu : {d.get(chr(105)+chr(115)+chr(115)+chr(117)+chr(101)+chr(114))!r}, attendu {expected!r}"; print("Issuer OIDC public confirmé derrière Traefik.")' "$public_oidc_url"
  edge_headers="$(curl --silent --show-error --head "http://127.0.0.1:${EDGE_LOCAL_PORT}/")"
  silent_sso_headers="$(curl --silent --show-error --head "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html")"
  printf '%s' "$silent_sso_headers" | grep -iq '^X-Frame-Options: SAMEORIGIN' || die "Le callback OIDC silencieux doit autoriser uniquement l'intégration same-origin."
  printf '%s' "$silent_sso_headers" | grep -iq '^X-Content-Type-Options: nosniff' || die "L'en-tête nosniff est absent du callback OIDC silencieux."
  printf '%s' "$silent_sso_headers" | grep -Fiq "Content-Security-Policy: default-src 'none'; script-src 'unsafe-inline'; frame-ancestors 'self'; base-uri 'none'" || die "La CSP restrictive du callback OIDC silencieux est absente."
  curl --fail --silent --show-error "http://127.0.0.1:${EDGE_LOCAL_PORT}/silent-check-sso.html" | grep -Fq 'parent.postMessage(location.href, location.origin)' || die "Le callback OIDC silencieux servi par le frontend est incomplet."
  for header in "Strict-Transport-Security:" "X-Content-Type-Options: nosniff" "X-Frame-Options: DENY" "Referrer-Policy: strict-origin-when-cross-origin"; do
    printf '%s' "$edge_headers" | grep -iq "$header" || die "En-tête de sécurité absent de la réponse Traefik : $header"
  done
  api_denial="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/auth/me" || true)"
  [[ "$api_denial" == "401" ]] || die "La route API via Traefik devait refuser l'accès anonyme avec HTTP 401, reçu $api_denial."
  admin_denial="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/api/admin/products?limit=100" || true)"
  [[ "$admin_denial" == "401" ]] || die "La route administrative API devait refuser l'accès anonyme avec HTTP 401, reçu $admin_denial."
  admin_console_code="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:${EDGE_LOCAL_PORT}/admin/realms/master" || true)"
  [[ "$admin_console_code" == "404" ]] || die "Le chemin Keycloak /admin doit rester non routé par Traefik (HTTP 404 attendu, reçu $admin_console_code)."
  log "Traefik : OIDC public, API protégée (401), console Keycloak non routée et en-têtes de sécurité confirmés."

  log "Vérification des cibles Prometheus, de PostgreSQL et des alertes"
  local targets_json query_json rules_json
  local prometheus_ready="false"
  for attempt in {1..30}; do
    targets_json="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/targets?state=active" 2>/dev/null || true)"
    if [[ -n "$targets_json" ]] && printf '%s' "$targets_json" | python3 -c '
import json, sys
data = json.load(sys.stdin)["data"]["activeTargets"]
expected = {"fastapi", "postgres", "keycloak", "kafka-order-audit-consumer"}
states = {target["labels"].get("job"): target["health"] for target in data}
missing = expected - set(states)
down = {name: states.get(name) for name in expected if states.get(name) != "up"}
if missing or down:
    raise SystemExit(f"Cibles manquantes={sorted(missing)}, indisponibles={down}")
' >/dev/null 2>&1; then
      query_json="$(curl --fail --silent --show-error --get --data-urlencode 'query=pg_up' "http://127.0.0.1:9090/api/v1/query" 2>/dev/null || true)"
      if [[ -n "$query_json" ]] && printf '%s' "$query_json" | python3 -c '
import json, sys
results = json.load(sys.stdin).get("data", {}).get("result", [])
values = [
    float(item["value"][1])
    for item in results
    if isinstance(item.get("value"), list) and len(item["value"]) == 2
]
if not any(value == 1.0 for value in values):
    raise SystemExit("La métrique pg_up ne confirme pas une connexion PostgreSQL valide.")
' >/dev/null 2>&1; then
        rules_json="$(curl --fail --silent --show-error "http://127.0.0.1:9090/api/v1/rules?type=alert" 2>/dev/null || true)"
        if [[ -n "$rules_json" ]] && printf '%s' "$rules_json" | python3 -c '
import json, sys
groups = json.load(sys.stdin).get("data", {}).get("groups", [])
names = {rule.get("name") for group in groups for rule in group.get("rules", [])}
required = {"PmeScrapeTargetDown", "PmePostgresUnavailable", "PmeKafkaOrderConsumerDeadLettered"}
missing = required - names
if missing:
    raise SystemExit(f"Règles Prometheus absentes : {sorted(missing)}")
' >/dev/null 2>&1; then
          prometheus_ready="true"
          break
        fi
      fi
    fi
    sleep 2
  done
  [[ "$prometheus_ready" == "true" ]] || die "Prometheus n'a pas rendu UP les quatre cibles, confirmé pg_up=1 et chargé les alertes dans les 60 secondes."
  log "Prometheus : 4 cibles métier UP, PostgreSQL joignable et règles d'alerte chargées."

  local keycloak_code
  keycloak_code="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:8081/realms/pme/.well-known/openid-configuration" || true)"
  case "$keycloak_code" in
    200|301|302|303|307|308) log "Endpoint OIDC Keycloak joignable (HTTP $keycloak_code)" ;;
    *) die "Endpoint OIDC Keycloak non disponible (HTTP $keycloak_code)." ;;
  esac

  verify_catalogue_and_stock
  if [[ "$CUSTOM_CONTEXT" == "false" ]]; then
    seed_observability_metrics
  log "Vérification finale de la topologie, du quorum etcd et du placement des workloads"
    validate_lab_topology --namespace "$NAMESPACE"
  fi
  kube -n "$NAMESPACE" get pods -o wide
  print_urls
}

case "$ACTION" in
  status)
    run_status
    ;;
  stop)
    run_stop
    ;;
  up)
    trap 'rc=$?; if [[ "$rc" -ne 0 ]]; then echo; echo "Le déploiement a échoué. Diagnostic Kubernetes :" >&2; show_diagnostics >&2; fi' EXIT
    run_up
    trap - EXIT
    ;;
esac
