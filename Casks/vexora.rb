cask "vexora" do
  arch arm: "arm64", intel: "x86_64"

  version "1.0.6"
  sha256 arm:   "8e58abc24647e99102e474e469efb35a887b6c1ec7849bb90bd2b591b20865df",
         intel: "b6bf39a58b0f49b3f9c2e0144fcdd076ad9142eba98a9dee67d3c85855781819"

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
