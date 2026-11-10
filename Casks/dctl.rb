cask "dctl" do
  arch arm: "arm64", intel: "x86_64"

  version "0.4.16"
  sha256 arm:   "4c96fcd468e6aab4ce741224db08a636ef54bfdc9f6b0c3706d73827f64254e4",
         intel: "04b4127cda35b81046fa0646b1724d7907475d59e40feb19806e7af0c96c7529"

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
