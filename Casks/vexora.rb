cask "vexora" do
  arch arm: "arm64", intel: "x86_64"

  version "1.0.13"
  sha256 arm:   "444ce611f25ba2915333a6260b45c6946e737871389b9d01bedeaf16f51cd943",
         intel: "538a2aec8097871f1d50f731d65b2061ea4d8b3339aa132dd55174e6be2aa683"

  url "https://github.com/vishal-9878/vexora/releases/download/v#{version}/vexora-#{version}-macos-#{arch}.pkg"
  name "Vexora"
  desc "Agentless desktop app for Docker, PM2 and Kubernetes on many servers, over SSH"
  homepage "https://github.com/vishal-9878/vexora"

  livecheck do
    url :url
    strategy :github_latest
  end

  pkg "vexora-#{version}-macos-#{arch}.pkg"

  uninstall pkgutil: ["io.github.vishal-9878.vexora", "io.github.vishal-9878.dynakube", "io.github.vishal-9878.adheera", "io.github.vishal-9878.dctl"],
            delete:  [
              "/Applications/vexora.app",
              "/usr/local/bin/vexora",
              "/usr/local/bin/vexora-ui",
              "/usr/local/lib/vexora",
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
    "~/.cache/vexora",
    "~/.config/vexora",
    "~/.cache/dynakube",
    "~/.config/dynakube",
    "~/.cache/adheera",
    "~/.config/adheera",
    "~/.cache/dctl",
    "~/.config/dctl",
  ]
end
