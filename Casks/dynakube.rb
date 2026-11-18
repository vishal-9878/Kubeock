cask "dynakube" do
  arch arm: "arm64", intel: "x86_64"

  version "1.0.0"
  sha256 arm:   "ef15541697361b7905b1462c42a1b19f9da0077459b4a9efc25a50e45dbf62b3",
         intel: "319ae3fac51ddc8a43d7376c5e5dfe3f5698fb9a2e604cf3f505b0bf4f836933"

  url "https://github.com/vishal-9878/dynakube/releases/download/v#{version}/dynakube-#{version}-macos-#{arch}.pkg"
  name "DynaKube"
  desc "Agentless desktop app for Docker, PM2 and Kubernetes on many servers, over SSH"
  homepage "https://github.com/vishal-9878/dynakube"

  livecheck do
    url :url
    strategy :github_latest
  end

  pkg "dynakube-#{version}-macos-#{arch}.pkg"

  uninstall pkgutil: ["io.github.vishal-9878.dynakube", "io.github.vishal-9878.adheera", "io.github.vishal-9878.dctl"],
            delete:  [
              "/Applications/dynakube.app",
              "/usr/local/bin/dynakube",
              "/usr/local/bin/dynakube-ui",
              "/usr/local/lib/dynakube",
              "/Applications/adheera.app",
              "/usr/local/bin/adheera",
              "/usr/local/bin/adheera-ui",
              "/usr/local/lib/adheera",
              "/Applications/dctl.app",
              "/usr/local/bin/dctl",
              "/usr/local/bin/dctl-ui",
              "/usr/local/lib/dctl",
            ]

  zap trash: [
    "~/.cache/dynakube",
    "~/.config/dynakube",
    "~/.cache/adheera",
    "~/.config/adheera",
    "~/.cache/dctl",
    "~/.config/dctl",
  ]
end
