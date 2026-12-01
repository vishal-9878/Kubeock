cask "vexora" do
  arch arm: "arm64", intel: "x86_64"

  version "1.0.16"
  sha256 arm:   "d40bd046d02e7c312cafb35e87a5c81bad41d2becfe068b7ca599c54fa81d970",
         intel: "5361b4a8fadaf3ff97e14aa14b7d9b854446580da9ddebbdb04adacee28b68be"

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
