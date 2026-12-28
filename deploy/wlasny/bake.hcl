# Jeden obraz na dwa procesory: docker buildx bake -f deploy/wlasny/bake.hcl (z głównego folderu repozytorium).
# Wysyła do rejestru dopiero `--push`; ten krok robi tylko osoba wydająca.
variable "OBRAZ" { default = "ghcr.io/jann5/openkamil-serwer" }
variable "WERSJA" { default = "robocza" }

group "default" { targets = ["serwer"] }

target "baza" {
  context   = "."
  platforms = ["linux/amd64", "linux/arm64"]
}

target "serwer" {
  context   = "deploy/wlasny/obraz"
  contexts  = { "openkamil:baza" = "target:baza" }
  args      = { PUBLICZNY = "1" }
  platforms = ["linux/amd64", "linux/arm64"]
  tags      = ["${OBRAZ}:${WERSJA}"]
}
