cask "dctl" do
  arch arm: "arm64", intel: "x86_64"

  version "0.4.11"
  sha256 arm:   "4cb60b36deca9ec7a4e9348ff803b9b4e50689fa66edf318d6cb2091f8dc33e0",
         intel: "3307818a2f58ef5c2ed0bbfabb3d24cd935f9ff355064a6343d269ca7d44f151"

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
