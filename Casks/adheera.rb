cask "adheera" do
  arch arm: "arm64", intel: "x86_64"

  version "0.6.4"
  sha256 arm:   "8ad0634982fe3d51579cf0eb1a5cb523f089fd114692d7f4f6d9aa874f85200f",
         intel: "692887b15a98fe817c4b6c549d58cb59d9cdc9d8e433f760716af2350c14d5ac"

  url "https://github.com/vishal-9878/adheera/releases/download/v#{version}/adheera-#{version}-macos-#{arch}.pkg"
  name "Adheera"
  desc "Agentless desktop app for Docker, PM2 and Kubernetes on many servers, over SSH"
  homepage "https://github.com/vishal-9878/adheera"

  livecheck do
    url :url
    strategy :github_latest
  end

  pkg "adheera-#{version}-macos-#{arch}.pkg"

  uninstall pkgutil: ["io.github.vishal-9878.adheera", "io.github.vishal-9878.dctl"],
            delete:  [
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
    "~/.cache/adheera",
    "~/.config/adheera",
    "~/.cache/dctl",
    "~/.config/dctl",
  ]
end
