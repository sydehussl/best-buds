#!/usr/bin/env bash
# Pull the newest setup files and image, restart if the image changed, and go
# back to the previous image if the new one does not become healthy.
set -euo pipefail

main() {
  cd "$(dirname "$(readlink -f "$0")")/.."
  mkdir -p .state
  exec 9>.state/update.lock
  flock -n 9 || { echo "Another update is running"; exit 0; }

  local ref keep container previous="" latest
  git pull --ff-only --quiet
  ref=$(docker compose config --images)
  keep="${ref%:*}:previous"

  # Tag the working image before pulling. Docker can delete an image as soon as
  # nothing is tagged with it, which would leave nothing to go back to.
  container=$(docker compose ps -q app)
  if [[ -n $container && $(docker inspect --format '{{.State.Health.Status}}' "$container") == healthy ]]; then
    docker tag "$(docker inspect --format '{{.Image}}' "$container")" "$keep" ||
      echo "Could not save the running image, so an older one is the fallback" >&2
  fi
  previous=$(docker image inspect --format '{{.Id}}' "$keep" 2>/dev/null || true)

  docker compose pull --quiet
  latest=$(docker image inspect --format '{{.Id}}' "$ref")

  if [[ -n $previous && $latest == "$(cat .state/bad-image 2>/dev/null || true)" ]]; then
    echo "Newest image already failed on this Pi, staying on the previous one"
    docker tag "$keep" "$ref"
    docker compose up -d --wait --wait-timeout 180
    exit 0
  fi

  if docker compose up -d --wait --wait-timeout 180; then
    rm -f .state/bad-image
    [[ $latest == "$previous" ]] || echo "Now running $latest"
    docker image prune -f >/dev/null
    exit 0
  fi

  docker compose logs --tail 50 app >&2 || true
  if [[ -z $previous || $previous == "$latest" ]]; then
    echo "The app did not become healthy and there is no other image to go back to" >&2
    exit 1
  fi
  echo "New image did not become healthy, going back to $previous" >&2
  echo "$latest" > .state/bad-image
  docker tag "$keep" "$ref"
  docker compose up -d --wait --wait-timeout 180
  exit 1
}

# One function, so bash has read the whole script before git pull can change it.
main "$@"
