cask "dctl" do
  arch arm: "arm64", intel: "x86_64"

  version "0.5.0"
  sha256 arm:   "9a6c033c01f20de5142e7c353a7c69bbef81e0225ea978e9b2c8cc05fec0788c",
         intel: "53eded3c377a0c7637579433cc857df578a12263abe84600444cbb6ac1e17c0d"

  url "https://github.com/vishal-9878/dctl/releases/download/v#{version}/dctl-#{version}-macos-#{arch}.pkg"
  name "dctl"
  desc "Agentless desktop app for Docker and PM2 on many servers, over SSH"
  homepage "https://github.com/vishal-9878/dctl"

  livecheck do
    url :url
    strategy :github_latest
  end

  pkg "dctl-#{version}-macos-#{arch}.pkg"

  uninstall pkgutil: "io.github.vishal-9878.dctl",
            delete:  [
              "/Applications/dctl.app",
              "/usr/local/bin/dctl",
              "/usr/local/bin/dctl-ui",
              "/usr/local/lib/dctl",
            ]

  zap trash: [
    "~/.cache/dctl",
    "~/.config/dctl",
  ]
end
