cask "dctl" do
  arch arm: "arm64", intel: "x86_64"

  version "0.5.3"
  sha256 arm:   "2d152d21802ebfe83cf9b7e7cb7f57e0eadece4e91bdd365a9bfdc78e0845cc6",
         intel: "22d881061a7078c5162a25d25896c1b53053b3a83125883cb908f2975dcb2f7c"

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
